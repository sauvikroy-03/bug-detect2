"""
Feature extraction for the XGBoost defect-prediction model.

Extracts all 24 features matching the training dataset:
  in_degree, out_degree, total_degree, depth, is_leaf, is_root,
  dependency_ratio, degree_centrality, in_degree_centrality,
  out_degree_centrality, betweenness_centrality, closeness_centrality,
  pagerank, loc, functions, classes, loops, if_else,
  cyclomatic_complexity, avg_function_length, comment_density,
  num_of_developers, code_churn, commit_frequency

Extended with Graph Laplacian matrix eigenvalues for failure propagation analysis.
"""
from __future__ import annotations

import ast
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import networkx as nx
import numpy as np

# GitHub integration (optional)
try:
    from github import Github, GithubException
    GITHUB_AVAILABLE = True
except ImportError:
    GITHUB_AVAILABLE = False


# ---------------------------------------------------------------------------
# GitHub helpers
# ---------------------------------------------------------------------------

def _extract_repo_identifier(repo_url: str) -> Optional[str]:
    """Extract 'owner/repo' from a GitHub URL."""
    pattern = r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$"
    match = re.search(pattern, repo_url)
    return match.group(1) if match else None


def _fetch_github_stats(repo_url: str, token: str) -> dict[str, dict]:
    """
    Fetch per-file git stats from GitHub API.
    """
    if not GITHUB_AVAILABLE or not token:
        return {}

    repo_id = _extract_repo_identifier(repo_url)
    if not repo_id:
        print(f"⚠️ [Features] Could not parse GitHub repo from URL: {repo_url}")
        return {}

    try:
        g = Github(token)
        repo = g.get_repo(repo_id)
        stats: dict[str, dict] = {}

        print(f"📡 [Features] Fetching GitHub stats for {repo_id}...")

        commits = list(repo.get_commits()[:500])
        total_commits = len(commits)

        file_commits: dict[str, set] = {}
        file_churn: dict[str, int] = {}
        file_commit_count: dict[str, int] = {}

        for commit in commits:
            try:
                for file in commit.files:
                    path = file.filename
                    author = commit.author.email if commit.author else "unknown"

                    file_commits.setdefault(path, set()).add(author)
                    file_churn[path] = file_churn.get(path, 0) + (file.additions + file.deletions)
                    file_commit_count[path] = file_commit_count.get(path, 0) + 1
            except Exception:
                continue

        for path in file_commits:
            stats[path] = {
                "num_of_developers": len(file_commits[path]),
                "code_churn": file_churn.get(path, 0),
                "commit_frequency": round(file_commit_count.get(path, 0) / max(total_commits, 1), 4),
            }

        print(f"✅ [Features] GitHub stats fetched for {len(stats)} files.")
        return stats

    except GithubException as e:
        print(f"❌ [Features] GitHub API error: {e}")
        return {}
    except Exception as e:
        print(f"❌ [Features] Unexpected GitHub error: {e}")
        return {}


# ---------------------------------------------------------------------------
# AST helpers
# ---------------------------------------------------------------------------

def _count_cyclomatic(tree: ast.AST) -> int:
    """McCabe complexity = 1 + branching nodes."""
    branch_nodes = (
        ast.If, ast.For, ast.While, ast.ExceptHandler,
        ast.With, ast.Assert, ast.IfExp,
        ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp,
        ast.BoolOp,
    )
    return 1 + sum(1 for _ in ast.walk(tree) if isinstance(_, branch_nodes))


def _count_loops(tree: ast.AST) -> int:
    return sum(1 for _ in ast.walk(tree) if isinstance(_, (ast.For, ast.While)))


def _count_if_else(tree: ast.AST) -> int:
    return sum(1 for _ in ast.walk(tree) if isinstance(_, ast.If))


def _analyse_file(file_path: Path) -> dict:
    """Return all AST-derived metrics for one Python file."""
    try:
        source = file_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return _zero_metrics()

    lines = source.splitlines()
    loc = len(lines)

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {**_zero_metrics(), "loc": loc}

    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes   = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]

    fn_lengths = []
    for fn in functions:
        end = getattr(fn, "end_lineno", None) or fn.lineno
        fn_lengths.append(max(1, end - fn.lineno))
    avg_fn_len = round(sum(fn_lengths) / len(fn_lengths), 2) if fn_lengths else 0.0

    comment_lines = sum(1 for ln in lines if ln.strip().startswith("#"))
    comment_density = round(comment_lines / max(loc, 1), 4)

    return {
        "loc":                   loc,
        "functions":             len(functions),
        "classes":               len(classes),
        "loops":                 _count_loops(tree),
        "if_else":               _count_if_else(tree),
        "cyclomatic_complexity": _count_cyclomatic(tree),
        "avg_function_length":   avg_fn_len,
        "comment_density":       comment_density,
    }


def _zero_metrics() -> dict:
    return {
        "loc":                   0,
        "functions":             0,
        "classes":               0,
        "loops":                 0,
        "if_else":               0,
        "cyclomatic_complexity": 1,
        "avg_function_length":   0.0,
        "comment_density":       0.0,
    }


def _compute_depths(graph: nx.DiGraph) -> dict[str, int]:
    """BFS from all root nodes to assign depth."""
    depths = {}
    roots = [n for n in graph.nodes if graph.in_degree(n) == 0]
    if not roots:
        roots = list(graph.nodes)[:1]

    for root in roots:
        for node, depth in nx.single_source_shortest_path_length(graph, root).items():
            if node not in depths or depth < depths[node]:
                depths[node] = depth

    for node in graph.nodes:
        depths.setdefault(node, 0)

    return depths


# ---------------------------------------------------------------------------
# Public Data Structure with Laplacian Analytics
# ---------------------------------------------------------------------------

@dataclass
class ModuleFeatures:
    module: str

    # Graph topology
    in_degree:              int
    out_degree:             int
    total_degree:           int
    depth:                  int
    is_leaf:                int
    is_root:                int
    dependency_ratio:       float

    # Centrality
    degree_centrality:      float
    in_degree_centrality:   float
    out_degree_centrality:  float
    betweenness_centrality: float
    closeness_centrality:   float
    pagerank:               float

    # AST metrics
    loc:                    int
    functions:              int
    classes:                int
    loops:                  int
    if_else:                int
    cyclomatic_complexity:  float
    avg_function_length:    float
    comment_density:        float

    # Git-history
    num_of_developers:      int
    code_churn:             int
    commit_frequency:       float

    # Graph Theory / Laplacian Extensions for BugScope Research
    cycle_count:            int
    betweenness:            float
    fiedler_value:          float   # Algebraic connectivity metric
    laplacian_centrality:   float   # Energy change matrix score


def extract_features(
    graph: nx.DiGraph,
    repo_path: Path | None = None,
    repo_url: str | None = None,
    github_token: str | None = None,
) -> list[dict]:
    """
    Extract all matching XGBoost pipeline features, fully extended
    with Graph Laplacian matrix eigenvalues for failure propagation analysis.
    """
    n = graph.number_of_nodes()
    nodes_list = list(graph.nodes())

    # --- ADVANCED GRAPH LAPLACIAN COMPUTATION ---
    fiedler_map = {node: 0.0 for node in graph.nodes}
    laplacian_cent_map = {node: 0.0 for node in graph.nodes}

    if n > 1:
        try:
            undirected_graph = graph.to_undirected()
            
            # Extract Adjacency matrix and compute Degrees manually for complete math type safety
            A_matrix = nx.to_numpy_array(undirected_graph)
            D_matrix = np.diag(np.sum(A_matrix, axis=1))
            
            # Core Laplacian formulation: L = D - A
            L_matrix = D_matrix - A_matrix
            
            # Real numbers conversion and sorting eigenvalues
            eigenvalues = np.sort(np.real(np.linalg.eigvals(L_matrix)))
            
            # Fiedler score extraction (2nd smallest eigenvalue)
            fiedler_score = round(float(eigenvalues[1]), 6) if len(eigenvalues) > 1 else 0.0
            for node in graph.nodes:
                fiedler_map[node] = fiedler_score
                
            # Compute Full Laplacian Energy via explicit NumPy square operation
            full_energy = float(np.sum(np.square(eigenvalues)))
            
            # Compute Laplacian Energy Centrality drop per module node boundary
            for idx, node in enumerate(nodes_list):
                sub_graph = undirected_graph.copy()
                sub_graph.remove_node(node)
                
                if sub_graph.number_of_nodes() > 1:
                    sub_A = nx.to_numpy_array(sub_graph)
                    sub_D = np.diag(np.sum(sub_A, axis=1))
                    sub_L = sub_D - sub_A
                    
                    sub_eigenvalues = np.real(np.linalg.eigvals(sub_L))
                    sub_energy = float(np.sum(np.square(sub_eigenvalues)))
                    
                    laplacian_cent_map[node] = round(float(full_energy - sub_energy), 6)
                else:
                    laplacian_cent_map[node] = round(full_energy, 6)
                    
        except Exception as e:
            print(f"❌ [Laplacian Core Error Fix] Could not calculate matrix eigenvalues: {e}")

    # --- Centrality metrics ---
    deg_centrality     = nx.degree_centrality(graph)         if n else {}
    in_deg_centrality  = nx.in_degree_centrality(graph)      if n else {}
    out_deg_centrality = nx.out_degree_centrality(graph)     if n else {}
    betweenness        = nx.betweenness_centrality(graph)    if n else {}
    closeness          = nx.closeness_centrality(graph)      if n else {}
    pagerank           = nx.pagerank(graph, alpha=0.85)      if n else {}
    depths             = _compute_depths(graph)              if n else {}

    # --- Cycle count per node ---
    cycle_map: dict[str, int] = {node: 0 for node in graph.nodes}
    try:
        for cycle in nx.simple_cycles(graph):
            for node in cycle:
                cycle_map[node] = cycle_map.get(node, 0) + 1
    except Exception:
        pass

    # --- File index for AST ---
    file_index: dict[str, Path] = {}
    if repo_path is not None:
        for py_file in repo_path.rglob("*.py"):
            rel = py_file.relative_to(repo_path).as_posix().replace("/", ".")
            mod_name = rel.removesuffix(".py")
            if mod_name.endswith(".__init__"):
                mod_name = mod_name.removesuffix(".__init__")
            file_index[mod_name] = py_file
            
            # Smart Fallback fallback matcher for modules defined inside parent paths
            short_name = py_file.stem
            if short_name not in file_index:
                file_index[short_name] = py_file

    # --- GitHub stats ---
    github_stats: dict[str, dict] = {}
    if repo_url and github_token:
        github_stats = _fetch_github_stats(repo_url, github_token)

    def _github_key(node: str) -> str:
        return node.replace(".", "/") + ".py"

    features: list[dict] = []

    for node in graph.nodes:
        in_deg  = graph.in_degree(node)
        out_deg = graph.out_degree(node)
        tot_deg = in_deg + out_deg
        cycles  = cycle_map.get(node, 0)
        btwn    = round(betweenness.get(node, 0.0), 6)

        # AST matching with fallback checking
        file_path = file_index.get(node) or file_index.get(node.split(".")[-1])
        if file_path and file_path.exists():
            ast_m = _analyse_file(file_path)
        else:
            est_loc = max(20, tot_deg * 12)
            ast_m = {
                "loc":                   est_loc,
                "functions":             max(1, out_deg),
                "classes":               max(0, in_deg // 3),
                "loops":                 max(0, out_deg // 2),
                "if_else":               max(0, out_deg),
                "cyclomatic_complexity": 1 + out_deg,
                "avg_function_length":   max(5.0, est_loc / max(1, out_deg)),
                "comment_density":       0.05,
            }

        loc = ast_m["loc"]
        cc  = ast_m["cyclomatic_complexity"]

        gh = github_stats.get(_github_key(node), {})
        if gh:
            num_devs   = gh["num_of_developers"]
            code_churn = gh["code_churn"]
            commit_freq = gh["commit_frequency"]
        else:
            num_devs    = max(1, math.ceil(btwn * 10) + (1 if in_deg > 3 else 0))
            code_churn  = max(0, loc + out_deg * 8)
            commit_freq = round((in_deg + out_deg) / 4.0, 4)

        row = ModuleFeatures(
            module=node,
            in_degree=int(in_deg),
            out_degree=int(out_deg),
            total_degree=int(tot_deg),
            depth=int(depths.get(node, 0)),
            is_leaf=int(out_deg == 0),
            is_root=int(in_deg == 0),
            dependency_ratio=round(out_deg / (tot_deg + 1), 4),
            degree_centrality=round(deg_centrality.get(node, 0.0), 6),
            in_degree_centrality=round(in_deg_centrality.get(node, 0.0), 6),
            out_degree_centrality=round(out_deg_centrality.get(node, 0.0), 6),
            betweenness_centrality=round(btwn, 6),
            closeness_centrality=round(closeness.get(node, 0.0), 6),
            pagerank=round(pagerank.get(node, 0.0), 6),
            loc=int(loc),
            functions=int(ast_m["functions"]),
            classes=int(ast_m["classes"]),
            loops=int(ast_m["loops"]),
            if_else=int(ast_m["if_else"]),
            cyclomatic_complexity=float(cc),
            avg_function_length=float(ast_m["avg_function_length"]),
            comment_density=float(ast_m["comment_density"]),
            num_of_developers=int(num_devs),
            code_churn=int(code_churn),
            commit_frequency=float(commit_freq),
            cycle_count=int(cycles),
            betweenness=btwn,
            fiedler_value=float(fiedler_map.get(node, 0.0)),
            laplacian_centrality=float(laplacian_cent_map.get(node, 0.0))
        )
        features.append(asdict(row))

    return features