"""90K-Scale Typed NetworkX Knowledge Graph with Entity Abstraction, Bucketed Hybrid Linking, and Blast Radius."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

import networkx as nx

from .schemas import EntityMetadata, GraphDiff, GraphPathStep, Insight, Record
from .semantics import SemanticEngine


@dataclass
class ClusterCandidate:
    cluster_id: str
    record_ids: list[str]
    records: list[Record]
    shared_entities: list[str]
    graph_path: list[list[str]]
    graph_path_detailed: list[GraphPathStep]
    connectedness: float
    hybrid_edge_count: int
    avg_semantic_sim: float
    novelty: bool = False


# Relationship provenance (how an edge is known):
#   reference - declared by the entity catalogue / relationships file (static, known from Day 1)
#   observed  - stated directly by a source record (record -> its own fields, explicit `contradicts`)
#   derived   - entity-to-entity link derived from co-occurrence of both entities in a source record
#   inferred  - record-to-record link inferred from semantic similarity + shared entities (not causation)
OBSERVED_RELATIONS = {
    "AFFECTS_APP", "TESTS_CONTROL", "IMPACTS_PROCESS", "OWNED_BY_BU", "IMPACTS_OBJECTIVE",
    "INDICATES_FAILURE_MODE", "RELATES_TO_THEME", "CONTRADICTS",
}
INFERRED_RELATIONS = {"HYBRID_LINK"}


def edge_provenance(relation: str) -> str:
    if relation in OBSERVED_RELATIONS:
        return "observed"
    if relation in INFERRED_RELATIONS:
        return "inferred"
    return "derived"


class KnowledgeGraph:
    """Maintains an evolving typed Knowledge Graph with O(N) entity-bucketed hybrid linking for 90K+ records."""

    def __init__(
        self,
        semantic_engine: SemanticEngine | None = None,
        semantic_threshold: float = 0.18,
        rolling_window_days: int = 7,
        graph_cfg: dict[str, float] | None = None,
    ) -> None:
        self.graph: nx.Graph = nx.Graph()
        # Construction constants (config/thresholds.yaml → graph); defaults match the shipped config.
        gc = graph_cfg or {}
        self.max_candidates = int(gc.get("max_candidates_per_record", 8))
        self.strong_link_min_shared = int(gc.get("strong_link_min_shared", 2))
        self.density_weight = float(gc.get("connectedness_density_weight", 0.5))
        self.louvain_resolution = float(gc.get("louvain_resolution", 0.8))
        self.louvain_seed = int(gc.get("louvain_seed", 42))
        self.novel_connectedness = float(gc.get("novel_default_connectedness", 0.5))
        self.max_links_per_record = int(gc.get("max_links_per_record", 4))
        self.candidate_lookback = int(gc.get("candidate_lookback", 16))
        self.novelty_sample_size = int(gc.get("novelty_sample_size", 600))
        self.novelty_max_bucket = int(gc.get("novelty_max_bucket", 80))
        self.semantic = semantic_engine or SemanticEngine()
        self.semantic_threshold = semantic_threshold
        self.rolling_window_days = rolling_window_days
        self.records_by_id: dict[str, Record] = {}
        self.entity_catalog: dict[str, EntityMetadata] = {}
        self.entity_record_index: dict[str, list[str]] = defaultdict(list)
        self._pending_contradictions: dict[str, list[str]] = defaultdict(list)
        self._hybrid_adj: dict[str, dict[str, float]] = defaultdict(dict)
        self._contradict_adj: dict[str, set[str]] = defaultdict(set)
        self._last_clusters: list[ClusterCandidate] = []
        self.daily_diffs: dict[int, GraphDiff] = {}
        self._prev_cluster_sizes: dict[str, int] = {}
        # Entity-to-entity adjacency (no record nodes): keeps traversals independent of record volume (ISS-01)
        self._entity_adj: dict[str, set[str]] = defaultdict(set)
        self._records_by_day: dict[int, list[Record]] = defaultdict(list)

    def reset(self) -> None:
        self.graph.clear()
        self.records_by_id.clear()
        self.entity_record_index.clear()
        self._pending_contradictions.clear()
        self._hybrid_adj.clear()
        self._contradict_adj.clear()
        self._last_clusters = []
        self.daily_diffs.clear()
        self._prev_cluster_sizes.clear()
        self._entity_adj.clear()
        self._records_by_day.clear()
        for ent in self.entity_catalog.values():
            self._register_catalogue_entity(ent)

    def load_entity_catalog(self, entities: list[EntityMetadata]) -> None:
        self.entity_catalog = {e.id: e for e in entities}
        for ent in entities:
            self._register_catalogue_entity(ent)

    def _register_catalogue_entity(self, ent: EntityMetadata) -> None:
        added_nodes: list[dict[str, Any]] = []
        added_edges: list[dict[str, Any]] = []
        self._ensure_entity_node(
            ent.id,
            ent.type,
            ent.name or ent.id,
            day=1,
            added_nodes=added_nodes,
            criticality=ent.criticality,
        )
        for tgt in ent.serves:
            self._ensure_entity_node(tgt, "process", tgt, day=1, added_nodes=added_nodes)
            self._ensure_edge(ent.id, tgt, "SERVES", day=1, added_edges=added_edges, provenance="reference")
        for dep in ent.depends_on:
            self._ensure_entity_node(dep, "application", dep, day=1, added_nodes=added_nodes)
            self._ensure_edge(ent.id, dep, "DEPENDS_ON", day=1, added_edges=added_edges, provenance="reference")
        for obj in ent.supports:
            self._ensure_entity_node(obj, "objective", obj, day=1, added_nodes=added_nodes)
            self._ensure_edge(ent.id, obj, "SUPPORTS_OBJECTIVE", day=1, added_edges=added_edges, provenance="reference")
        for rel in ent.relations:
            tgt = str(rel.get("target") or "").strip()
            if not tgt or tgt == ent.id:
                continue
            tcat = self.entity_catalog.get(tgt)
            self._ensure_entity_node(tgt, tcat.type if tcat else "entity", tgt, day=1, added_nodes=added_nodes)
            relation = str(rel.get("relation") or "related").strip().upper().replace(" ", "_")
            self._ensure_edge(ent.id, tgt, relation, day=1, added_edges=added_edges, provenance="reference")

    def _ensure_entity_node(
        self,
        node_id: str,
        node_type: str,
        label: str,
        day: int,
        added_nodes: list[dict[str, Any]],
        criticality: str | None = None,
    ) -> None:
        cat = self.entity_catalog.get(node_id)
        if not self.graph.has_node(node_id):
            attrs = {
                "id": node_id,
                "node_type": node_type,
                "label": cat.name if (cat and cat.name) else label,
                "name": cat.name if (cat and cat.name) else label,
                "criticality": criticality or (cat.criticality if cat else "medium"),
                "first_seen_day": day,
            }
            self.graph.add_node(node_id, **attrs)
            if len(added_nodes) < 250:
                added_nodes.append(attrs)
        elif cat:
            self.graph.nodes[node_id]["label"] = cat.name or label
            self.graph.nodes[node_id]["name"] = cat.name or label
            self.graph.nodes[node_id]["criticality"] = cat.criticality

    def _ensure_edge(
        self,
        u: str,
        v: str,
        relation: str,
        day: int,
        added_edges: list[dict[str, Any]],
        weight: float = 1.0,
        extra: dict[str, Any] | None = None,
        provenance: str | None = None,
    ) -> None:
        # Edge attributes are set once at first sighting and never mutated, so filtering on
        # `day` is sufficient to reconstruct any historical view without future properties.
        if not self.graph.has_edge(u, v):
            attrs = {
                "source": u,
                "target": v,
                "relation": relation,
                "day": day,
                "provenance": provenance or edge_provenance(relation),
                "weight": round(weight, 4),
                **(extra or {}),
            }
            self.graph.add_edge(u, v, **attrs)
            nodes = self.graph.nodes
            if nodes[u].get("node_type") != "record" and nodes[v].get("node_type") != "record":
                self._entity_adj[u].add(v)
                self._entity_adj[v].add(u)
            if len(added_edges) < 350:
                added_edges.append(attrs)

    def ingest_day(self, day: int, day_records: list[Record]) -> GraphDiff:
        """Incrementally add records for simulated day `day` with O(N) entity-bucketed hybrid linking."""
        added_nodes: list[dict[str, Any]] = []
        added_edges: list[dict[str, Any]] = []

        # Pre-warm embedding cache in one batch for today's records
        if day_records:
            self.semantic.warm_cache(day_records)

        new_records: list[Record] = []
        for rec in day_records:
            if rec.id in self.records_by_id:
                continue
            self.records_by_id[rec.id] = rec
            self._records_by_day[rec.day].append(rec)
            new_records.append(rec)

            rec_attrs = {
                "id": rec.id,
                "node_type": "record",
                "record_type": rec.type,
                "label": f"{rec.id} ({rec.type})",
                "day": rec.day,
                "ts": rec.ts,
                "severity": rec.severity,
                "text": rec.text,
                "status": rec.status,
                "completeness": rec.completeness,
                "delayed": rec.delayed,
            }
            self.graph.add_node(rec.id, **rec_attrs)
            if len(added_nodes) < 250:
                added_nodes.append(rec_attrs)

            entity_links = [
                (rec.app, "application", "AFFECTS_APP"),
                (rec.control, "control", "TESTS_CONTROL"),
                (rec.process, "process", "IMPACTS_PROCESS"),
                (rec.bu, "business_unit", "OWNED_BY_BU"),
                (rec.objective, "objective", "IMPACTS_OBJECTIVE"),
                (rec.failure_mode, "failure_mode", "INDICATES_FAILURE_MODE"),
                (rec.risk_theme, "risk_theme", "RELATES_TO_THEME"),
            ]
            for val, etype, rel in entity_links:
                if val:
                    self._ensure_entity_node(val, etype, val, day, added_nodes)
                    self._ensure_edge(rec.id, val, rel, day, added_edges)
                    self.entity_record_index[val].append(rec.id)

            # Auto-link application -> process -> objective topology edges when co-occurring in records
            if rec.app and rec.process:
                self._ensure_edge(rec.app, rec.process, "SERVES", day, added_edges, extra={"derived_from_record": rec.id})
            if rec.process and rec.objective:
                self._ensure_edge(
                    rec.process, rec.objective, "SUPPORTS_OBJECTIVE", day, added_edges, extra={"derived_from_record": rec.id}
                )
            if rec.control and rec.app:
                self._ensure_edge(rec.control, rec.app, "CONTROLS", day, added_edges, extra={"derived_from_record": rec.id})

            if rec.contradicts:
                if rec.contradicts in self.records_by_id:
                    self._ensure_edge(rec.id, rec.contradicts, "CONTRADICTS", day, added_edges)
                    self._contradict_adj[rec.id].add(rec.contradicts)
                    self._contradict_adj[rec.contradicts].add(rec.id)
                else:
                    self._pending_contradictions[rec.contradicts].append(rec.id)

            for source_id in self._pending_contradictions.pop(rec.id, []):
                self._ensure_edge(source_id, rec.id, "CONTRADICTS", day, added_edges)
                self._contradict_adj[source_id].add(rec.id)
                self._contradict_adj[rec.id].add(source_id)

        # Sparse-backbone Entity-Bucketed Hybrid Linking within rolling window (O(N) for 90K+ records)
        # Same window as the temporal scorer (replay.step_day): days [day - window + 1, day] (ISS-15)
        min_link_day = max(1, day - self.rolling_window_days + 1)
        for rec in new_records:
            anchors = self._strong_entities(rec)
            if not anchors:
                continue
            cand_ids: list[str] = []
            seen_cand: set[str] = {rec.id}
            for ent in anchors:
                bucket = self.entity_record_index.get(ent, [])
                for other_id in reversed(bucket[-self.candidate_lookback :]):
                    if other_id in seen_cand:
                        continue
                    other = self.records_by_id[other_id]
                    if other.day >= min_link_day:
                        seen_cand.add(other_id)
                        cand_ids.append(other_id)
                        if len(cand_ids) >= self.max_candidates:
                            break
                if len(cand_ids) >= self.max_candidates:
                    break

            if not cand_ids:
                continue

            cand_recs = [self.records_by_id[cid] for cid in cand_ids]
            sim_row = self.semantic.pair_similarities(rec, cand_recs)
            linked = 0
            for idx, cid in enumerate(cand_ids):
                other = self.records_by_id[cid]
                shared_strong = self._shared_strong_entities(rec, other)
                if not shared_strong:
                    continue
                sem_sim = float(sim_row[idx])
                if sem_sim >= self.semantic_threshold or len(shared_strong) >= self.strong_link_min_shared:
                    self._ensure_edge(
                        rec.id,
                        other.id,
                        "HYBRID_LINK",
                        day,
                        added_edges,
                        weight=sem_sim,
                        extra={
                            "shared_entities": shared_strong,
                            "semantic_similarity": round(sem_sim, 3),
                        },
                    )
                    self._hybrid_adj[rec.id][other.id] = round(sem_sim, 3)
                    self._hybrid_adj[other.id][rec.id] = round(sem_sim, 3)
                    linked += 1
                    if linked >= self.max_links_per_record:
                        break

        # Compute cluster growth diff once per day on active window records
        window_recs = [r for d in range(min_link_day, day + 1) for r in self._records_by_day.get(d, [])]
        clusters = self.get_candidate_clusters(window_records=window_recs)
        self._last_clusters = clusters
        cluster_growth: dict[str, int] = {}
        new_sizes: dict[str, int] = {}
        for c in clusters:
            sz = len(c.record_ids)
            new_sizes[c.cluster_id] = sz
            prev = self._prev_cluster_sizes.get(c.cluster_id, 0)
            if sz != prev:
                cluster_growth[c.cluster_id] = sz - prev
        self._prev_cluster_sizes = new_sizes

        diff = GraphDiff(
            day=day,
            added_nodes=added_nodes[:250],
            added_edges=added_edges[:350],
            cluster_growth=cluster_growth,
            total_nodes=self.graph.number_of_nodes(),
            total_edges=self.graph.number_of_edges(),
        )
        self.daily_diffs[day] = diff
        return diff

    @staticmethod
    def _strong_entities(r: Record) -> list[str]:
        return [v for v in (r.app, r.control, r.process, r.failure_mode, r.risk_theme) if v]

    @staticmethod
    def _shared_strong_entities(a: Record, b: Record) -> list[str]:
        shared: list[str] = []
        for attr in ("app", "control", "process", "failure_mode", "risk_theme"):
            va = getattr(a, attr)
            vb = getattr(b, attr)
            if va and vb and va == vb:
                shared.append(va)
        return shared

    def get_candidate_clusters(self, window_records: list[Record]) -> list[ClusterCandidate]:
        """Pure-Python BFS over _hybrid_adj (avoids NetworkX SubGraph overhead on 90K records)."""
        if not window_records:
            return []
        rec_map = {r.id: r for r in window_records}
        visited: set[str] = set()
        candidates: list[ClusterCandidate] = []

        for start_id in rec_map:
            if start_id in visited:
                continue
            comp: list[str] = []
            stack = [start_id]
            visited.add(start_id)
            edge_count = 0
            sims: list[float] = []
            while stack:
                u = stack.pop()
                comp.append(u)
                for v, sim in self._hybrid_adj.get(u, {}).items():
                    if v in rec_map:
                        if u < v:
                            edge_count += 1
                            sims.append(sim)
                        if v not in visited:
                            visited.add(v)
                            stack.append(v)

            if len(comp) < 2:
                continue
            rec_ids = comp if len(comp) > 200 else sorted(comp)
            recs = [rec_map[rid] for rid in rec_ids]
            if len(recs) <= 200:
                recs.sort(key=lambda r: (r.day, r.ts, r.id))
            shared_entities = self._cluster_entities(recs[:80])
            anchor = shared_entities[0] if shared_entities else rec_ids[0]
            cluster_id = f"CLU-{anchor}"
            path_pairs, path_detailed = self._build_explainable_paths(rec_ids[:25], shared_entities)

            max_edges = max(1, len(rec_ids) * (len(rec_ids) - 1) / 2)
            density = min(1.0, edge_count / max(1.0, min(max_edges, len(rec_ids) * 2.5)))
            entity_connections = sum(
                1 for rid in rec_ids[:50] for ent in shared_entities if self.graph.has_edge(rid, ent)
            )
            ent_ratio = entity_connections / max(1, min(50, len(rec_ids)) * max(1, len(shared_entities)))
            connectedness = round(min(1.0, self.density_weight * density + (1.0 - self.density_weight) * ent_ratio), 3)
            avg_sim = round(sum(sims) / len(sims), 3) if sims else 0.0

            candidates.append(
                ClusterCandidate(
                    cluster_id=cluster_id,
                    record_ids=rec_ids,
                    records=recs,
                    shared_entities=shared_entities,
                    graph_path=path_pairs,
                    graph_path_detailed=path_detailed,
                    connectedness=connectedness,
                    hybrid_edge_count=edge_count,
                    avg_semantic_sim=avg_sim,
                )
            )
        return candidates

    def detect_novel_communities(
        self,
        window_records: list[Record],
        known_cluster_record_sets: list[set[str]],
        min_community_size: int = 3,
    ) -> list[ClusterCandidate]:
        """Run Louvain community detection on structural record-entity projection (bounded for 90K)."""
        if len(window_records) < min_community_size:
            return []
        # Sample up to 600 highest-severity/most-recent records for Louvain novelty discovery
        bounded = sorted(window_records, key=lambda r: (-r.severity, -r.day))[: self.novelty_sample_size]
        rec_ids = sorted(r.id for r in bounded)
        rec_set = set(rec_ids)

        proj = nx.Graph()
        proj.add_nodes_from(rec_ids)
        # Inverted entity -> rec_ids index prevents O(N^2) loop
        ent_buckets: dict[str, list[str]] = defaultdict(list)
        for rid in rec_ids:
            for nbr in self.graph.neighbors(rid):
                if self.graph.nodes[nbr].get("node_type") in {"application", "control", "process", "failure_mode", "risk_theme"}:
                    ent_buckets[nbr].append(rid)

        for rlist in ent_buckets.values():
            if len(rlist) < 2 or len(rlist) > self.novelty_max_bucket:
                continue
            for i in range(len(rlist)):
                for j in range(i + 1, len(rlist)):
                    u, v = rlist[i], rlist[j]
                    if proj.has_edge(u, v):
                        proj[u][v]["weight"] += 1.0
                    else:
                        proj.add_edge(u, v, weight=1.0)

        if proj.number_of_edges() == 0:
            return []

        try:
            communities = nx.community.louvain_communities(proj, resolution=self.louvain_resolution, seed=self.louvain_seed)
        except Exception:
            communities = list(nx.community.greedy_modularity_communities(proj))

        novel_candidates: list[ClusterCandidate] = []
        for idx, comm in enumerate(communities):
            comm_recs = sorted([n for n in comm if n in rec_set])
            if len(comm_recs) < min_community_size:
                continue
            comm_set = set(comm_recs)
            if any(comm_set.issubset(known) for known in known_cluster_record_sets):
                continue
            recs = sorted([self.records_by_id[rid] for rid in comm_recs], key=lambda r: (r.day, r.ts, r.id))
            entities = self._cluster_entities(recs)
            path_pairs, path_detailed = self._build_explainable_paths(comm_recs[:30], entities)
            novel_candidates.append(
                ClusterCandidate(
                    cluster_id=f"NOVEL-{idx + 1}",
                    record_ids=comm_recs,
                    records=recs,
                    shared_entities=entities,
                    graph_path=path_pairs,
                    graph_path_detailed=path_detailed,
                    connectedness=self.novel_connectedness,
                    hybrid_edge_count=0,
                    avg_semantic_sim=0.0,
                    novelty=True,
                )
            )
        return novel_candidates

    def _edge_visible(self, u: str, v: str, max_day: int | None) -> bool:
        return max_day is None or int(self.graph[u][v].get("day", 1)) <= max_day

    def _entity_visible(self, nid: str, max_day: int | None) -> bool:
        if max_day is None or nid in self.entity_catalog:
            return True
        return int(self.graph.nodes[nid].get("first_seen_day", 1)) <= max_day

    def get_blast_radius(self, entities: list[str], max_hops: int = 2, max_day: int | None = None) -> list[str]:
        affected = set(entities)
        neighbors: set[str] = set()
        for ent in entities:
            if not self.graph.has_node(ent):
                continue
            # Traverse ONLY entity-to-entity edges (avoid traversing through 90K record nodes!)
            visited = {ent: 0}
            queue = deque([ent])
            while queue:
                curr = queue.popleft()
                dist = visited[curr]
                if dist >= max_hops:
                    continue
                for nbr in sorted(self._entity_adj.get(curr, ())):
                    if not self._edge_visible(curr, nbr, max_day) or not self._entity_visible(nbr, max_day):
                        continue
                    if nbr not in visited:
                        visited[nbr] = dist + 1
                        queue.append(nbr)
                        if nbr not in affected:
                            neighbors.add(nbr)
        return sorted(neighbors)

    def find_noise_candidates(self, window_records: list[Record]) -> list[tuple[list[Record], float]]:
        """90K-safe sparse similarity noise detector: finds similar texts with ZERO shared structural anchors."""
        if len(window_records) < 2:
            return []
        # Focus on recent records without existing hybrid links
        isolated = [
            r for r in window_records[-2000:]
            if not self._hybrid_adj.get(r.id)
        ]
        if len(isolated) < 2:
            return []
        pairs = self.semantic.sparse_similarity_pairs(isolated, threshold=self.semantic_threshold)
        adj: dict[int, list[tuple[int, float]]] = defaultdict(list)
        for i, j, sim in pairs:
            if not self._shared_strong_entities(isolated[i], isolated[j]):
                adj[i].append((j, sim))
                adj[j].append((i, sim))

        visited: set[int] = set()
        noise_groups: list[tuple[list[Record], float]] = []
        for idx in sorted(adj.keys()):
            if idx in visited:
                continue
            comp = [idx]
            visited.add(idx)
            sims: list[float] = []
            for nbr, sim in adj[idx]:
                if nbr not in visited:
                    visited.add(nbr)
                    comp.append(nbr)
                    sims.append(sim)
            if len(comp) >= 2:
                avg_sim = round(sum(sims) / len(sims), 3) if sims else self.semantic_threshold
                noise_groups.append(([isolated[k] for k in comp], avg_sim))
        return noise_groups[:15]

    def get_entity_detail(self, entity_id: str, max_day: int | None = None) -> dict[str, Any] | None:
        """Return segregated entity inspection payload matching the Trace Entity Modal."""
        if not self.graph.has_node(entity_id):
            return None
        ndata = self.graph.nodes[entity_id]
        cat = self.entity_catalog.get(entity_id)

        # Connected entity-to-entity links (abstracted from raw errors)
        connected_entities: list[dict[str, Any]] = []
        for nbr in sorted(self._entity_adj.get(entity_id, ())):
            nbr_data = self.graph.nodes[nbr]
            if not self._edge_visible(entity_id, nbr, max_day) or not self._entity_visible(nbr, max_day):
                continue
            edge_data = self.graph[entity_id][nbr]
            connected_entities.append(
                {
                    "source": entity_id,
                    "source_name": ndata.get("name", entity_id),
                    "target": nbr,
                    "target_name": nbr_data.get("name", nbr),
                    "target_type": nbr_data.get("node_type"),
                    "relation": str(edge_data.get("relation", "RELATED")).lower(),
                    "edge_source": edge_data.get("source", entity_id),
                    "edge_target": edge_data.get("target", nbr),
                    "provenance": edge_data.get("provenance", edge_provenance(str(edge_data.get("relation", "")))),
                    "first_seen_day": int(edge_data.get("day", 1)),
                    "derived_from_record": edge_data.get("derived_from_record"),
                }
            )

        # Potential reach (2-hop entity neighborhood + explicit path strings)
        reach_entities = self.get_blast_radius([entity_id], max_hops=2, max_day=max_day)
        inspect_paths: list[list[str]] = []
        for tgt in reach_entities[:20]:
            for nbr in sorted(self._entity_adj.get(entity_id, ())):
                if not self._edge_visible(entity_id, nbr, max_day) or not self._entity_visible(nbr, max_day):
                    continue
                if nbr == tgt:
                    inspect_paths.append([ndata.get("name", entity_id), self.graph.nodes[tgt].get("name", tgt)])
                    break
                if self.graph.has_edge(nbr, tgt) and self._edge_visible(nbr, tgt, max_day):
                    inspect_paths.append(
                        [
                            ndata.get("name", entity_id),
                            self.graph.nodes[nbr].get("name", nbr),
                            self.graph.nodes[tgt].get("name", tgt),
                        ]
                    )
                    break

        # Segregated error observations attached to this entity
        rec_ids = self.entity_record_index.get(entity_id, [])
        recs = [
            self.records_by_id[rid]
            for rid in rec_ids
            if rid in self.records_by_id and (max_day is None or self.records_by_id[rid].day <= max_day)
        ]
        by_type: dict[str, int] = defaultdict(int)
        for r in recs:
            by_type[r.type] += 1

        return {
            "id": entity_id,
            "type": ndata.get("node_type", cat.type if cat else "entity"),
            "name": ndata.get("name", cat.name if cat else entity_id),
            "criticality": ndata.get("criticality", cat.criticality if cat else "medium"),
            "potential_reach_count": len(reach_entities),
            "potential_reach": reach_entities,
            "inspect_paths": inspect_paths,
            "connected_entities": connected_entities,
            "error_count": len(recs),
            "errors_by_type": dict(by_type),
            "max_severity": max((r.severity for r in recs), default=0.0),
            "recent_observations": [
                r.model_dump() for r in sorted(recs, key=lambda x: (-x.day, -x.severity, x.id))[:25]
            ],
        }

    def serialize_abstract_map(
        self,
        max_day: int | None = None,
        insights: list[Insight] | None = None,
    ) -> dict[str, Any]:
        """Serialize ONLY the clean, abstracted entity dependency graph (zero 90K record clutter)."""
        insight_status_by_ent: dict[str, str] = {}
        rank = {"emerging": 4, "ambiguous": 3, "unknown_pattern": 2, "none": 1}
        for ins in insights or []:
            if ins.status == "none":
                continue
            for ent in ins.entities + ins.objectives_exposed:
                prev = insight_status_by_ent.get(ent)
                if prev is None or rank[ins.status] > rank.get(prev, 0):
                    insight_status_by_ent[ent] = ins.status

        nodes: list[dict[str, Any]] = []
        entity_ids: set[str] = set()
        for nid, data in self.graph.nodes(data=True):
            ntype = data.get("node_type")
            if ntype == "record":
                continue
            first_day = int(data.get("first_seen_day", 1))
            if max_day is not None and max_day > 0 and first_day > max_day and nid not in self.entity_catalog:
                continue
            entity_ids.add(nid)
            rec_ids = self.entity_record_index.get(nid, [])
            active_recs = [
                self.records_by_id[rid]
                for rid in rec_ids
                if rid in self.records_by_id and (max_day is None or self.records_by_id[rid].day <= max_day)
            ]
            layer = "source"
            if ntype in {"process", "control", "failure_mode", "risk_theme"}:
                layer = "process"
            elif ntype in {"objective", "business_unit"}:
                layer = "objective"

            nodes.append(
                {
                    "id": nid,
                    "node_type": ntype,
                    "layer": layer,
                    "label": data.get("name", nid),
                    "name": data.get("name", nid),
                    "criticality": data.get("criticality", "medium"),
                    "error_count": len(active_recs),
                    "max_severity": max((r.severity for r in active_recs), default=0.0),
                    "alert_status": insight_status_by_ent.get(nid, "normal"),
                    "first_seen_day": first_day,
                }
            )

        edges: list[dict[str, Any]] = []
        horizon = max_day if (max_day is not None and max_day > 0) else None
        for u in sorted(entity_ids):
            for v in sorted(self._entity_adj.get(u, ())):
                if u >= v or v not in entity_ids or not self._edge_visible(u, v, horizon):
                    continue
                data = self.graph[u][v]
                relation = data.get("relation", "RELATED")
                edges.append(
                    {
                        # stored source/target keep the declared direction (nx.Graph is undirected)
                        "source": data.get("source", u),
                        "target": data.get("target", v),
                        "relation": relation,
                        "provenance": data.get("provenance", edge_provenance(relation)),
                        "first_seen_day": int(data.get("day", 1)),
                        "derived_from_record": data.get("derived_from_record"),
                    }
                )
        return {"nodes": nodes, "edges": edges}

    def serialize_subgraph(self, max_day: int | None = None) -> dict[str, Any]:
        """Backward-compatible bounded serializer (caps raw record nodes at 200 so browser never freezes)."""
        nodes: list[dict[str, Any]] = []
        valid_ids: set[str] = set()
        rec_count = 0
        for nid, data in self.graph.nodes(data=True):
            node_day = data.get("day") or data.get("first_seen_day") or 1
            if max_day is not None and int(node_day) > max_day:
                continue
            if data.get("node_type") == "record":
                if rec_count >= 200:
                    continue
                rec_count += 1
            valid_ids.add(nid)
            nodes.append({"id": nid, **data})

        edges: list[dict[str, Any]] = []
        for u, v, data in self.graph.edges(data=True):
            if u in valid_ids and v in valid_ids:
                edge_day = data.get("day", 1)
                if max_day is not None and int(edge_day) > max_day:
                    continue
                edges.append({"source": u, "target": v, **data})
        return {"nodes": nodes, "edges": edges}

    def _cluster_entities(self, recs: list[Record]) -> list[str]:
        entities: list[str] = []
        seen: set[str] = set()
        for attr in ("app", "control", "process", "failure_mode", "risk_theme", "objective", "bu"):
            for r in recs:
                val = getattr(r, attr)
                if val and val not in seen:
                    seen.add(val)
                    entities.append(val)
        return entities

    def _build_explainable_paths(
        self, rec_ids: list[str], entities: list[str]
    ) -> tuple[list[list[str]], list[GraphPathStep]]:
        pairs: list[list[str]] = []
        detailed: list[GraphPathStep] = []
        rec_set = set(rec_ids)
        ent_set = set(entities)

        for rid in rec_ids:
            for nbr, data in self.graph[rid].items():
                rel = data.get("relation", "RELATED")
                if nbr in ent_set:
                    pairs.append([rid, nbr])
                    detailed.append(GraphPathStep(source=rid, target=nbr, relation=rel))
                elif nbr in rec_set and rid < nbr and rel in {"HYBRID_LINK", "CONTRADICTS"}:
                    pairs.append([rid, nbr])
                    detailed.append(GraphPathStep(source=rid, target=nbr, relation=rel))
        return pairs, detailed
