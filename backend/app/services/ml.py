"""
ML risk prediction using the trained XGBoost defect model.

Model: risk_model.pkl  (XGBClassifier, binary: 0=clean, 1=defective)
Input: 24 features per module (extracted by features.py)
Output: defect probability (class-1 probability) = risk score in [0, 1]

Falls back to a lightweight heuristic scorer if the model file is missing
so the app never crashes in environments without the .pkl file.
"""
from __future__ import annotations

import logging
import math
import pickle
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Feature column order expected by the model ──────────────────────────────
MODEL_FEATURES = [
    "in_degree", "out_degree", "total_degree", "depth", "is_leaf", "is_root",
    "dependency_ratio", "degree_centrality", "in_degree_centrality",
    "out_degree_centrality", "betweenness_centrality", "closeness_centrality",
    "pagerank", "loc", "functions", "classes", "loops", "if_else",
    "cyclomatic_complexity", "avg_function_length", "comment_density",
    "num_of_developers", "code_churn", "commit_frequency",
]

MODEL_PATH = Path(__file__).parent / "risk_model.pkl"

# ── Load model once at import time ───────────────────────────────────────────
_model = None
_threshold = 0.5
_model_loaded = False


def _load_model():
    global _model, _threshold, _model_loaded
    if _model_loaded:
        return _model
    _model_loaded = True

    if not MODEL_PATH.exists():
        logger.warning("XGBoost model not found at %s — using heuristic fallback.", MODEL_PATH)
        return None

    try:
        with open(MODEL_PATH, "rb") as f:
            payload = pickle.load(f)

        if isinstance(payload, dict):
            _model = payload["model"]
            _threshold = float(payload.get("threshold", 0.5))
            logger.info(
                "XGBoost model loaded. Threshold: %.4f | Features: %d",
                _threshold, len(payload.get("feature_columns", MODEL_FEATURES))
            )
        else:
            _model = payload
            _threshold = 0.5
            logger.info("XGBoost model loaded (legacy format).")

        return _model

    except Exception as exc:
        logger.error("Failed to load XGBoost model: %s — using heuristic fallback.", exc)
        return None


# ── Heuristic fallback ────────────────────────────────────────────────────────

def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def _heuristic_risk(feat: dict) -> float:
    score = (
        0.08   * feat.get("in_degree", 0)
        + 0.09 * feat.get("out_degree", 0)
        + 1.7  * feat.get("betweenness_centrality", feat.get("betweenness", 0))
        + 0.25 * feat.get("cycle_count", 0)
        + 0.0035 * feat.get("loc", feat.get("loc_proxy", 20))
        - 1.5
    )
    return round(float(_sigmoid(score)), 4)


# ── Public API ────────────────────────────────────────────────────────────────

def predict_module_risks(features: list[dict]) -> dict[str, float]:
    """
    Returns {module_name: risk_score} where risk_score is a plain Python float.
    """
    if not features:
        return {}

    model = _load_model()

    if model is not None:
        return _predict_xgboost(model, features)
    else:
        return _predict_heuristic(features)


def _predict_xgboost(model, features: list[dict]) -> dict[str, float]:
    try:
        import numpy as np

        rows = []
        for feat in features:
            row = [feat.get(col, 0) for col in MODEL_FEATURES]
            rows.append(row)

        X = np.array(rows, dtype=float)
        probas = model.predict_proba(X)   # shape (n, 2)
        risk_scores = probas[:, 1]        # class-1 = defective probability

        # ✅ Explicitly cast to Python float — fixes numpy.float32 serialization error

        print("Sample feature row:", rows[0])
        print("Risk scores:", list(risk_scores[:5]))
        return {
            feat["module"]: round(float(score), 4)
            for feat, score in zip(features, risk_scores)
        }

    except Exception as exc:
        logger.error("XGBoost prediction failed: %s — falling back to heuristic.", exc)
        return _predict_heuristic(features)


def _predict_heuristic(features: list[dict]) -> dict[str, float]:
    return {feat["module"]: _heuristic_risk(feat) for feat in features}


# ── Model metadata ────────────────────────────────────────────────────────────

def get_model_info() -> dict:
    model = _load_model()
    if model is None:
        return {
            "name": "Heuristic Scorer",
            "type": "rule-based",
            "features": ["in_degree", "out_degree", "betweenness_centrality", "cycle_count", "loc"],
            "n_features": 5,
            "active": False,
        }
    return {
        "name": "XGBoost Defect Classifier",
        "type": "XGBClassifier",
        "features": MODEL_FEATURES,
        "n_features": len(MODEL_FEATURES),
        "active": True,
        "threshold": float(_threshold),   # ✅ plain Python float
        "model_file": MODEL_PATH.name,
        "classes": [int(c) for c in model.classes_],
    }