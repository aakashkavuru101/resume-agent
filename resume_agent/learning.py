import math
from typing import Any, Dict, List, Sequence, Tuple

from .models import Job, Match, Profile
from .ranking import affinity

FEATURE_NAMES = [
    "fit_score",
    "role_affinity",
    "skill_affinity",
    "interest_affinity",
    "location_affinity",
    "description_detail",
]

SUCCESS_OUTCOMES = {"interview", "offer"}
FAILURE_OUTCOMES = {"rejected", "not_interested"}
OUTCOMES = SUCCESS_OUTCOMES | FAILURE_OUTCOMES | {"applied"}
MINIMUM_SAMPLES = 10


def feature_vector(profile: Profile, job: Job, fit_score: int) -> List[float]:
    text = job.title + " " + job.description
    return [
        fit_score / 100.0,
        affinity(profile.target_roles, job.title),
        affinity(profile.skills, text),
        affinity(profile.interests, text),
        affinity(profile.locations, job.description),
        min(len(job.description) / 4000.0, 1.0),
    ]


def attach_predictions(profile: Profile, matches: Sequence[Match], feedback: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    samples: List[Tuple[List[float], int]] = []
    for row in feedback:
        outcome = row.get("outcome")
        features = row.get("features")
        if outcome not in SUCCESS_OUTCOMES | FAILURE_OUTCOMES:
            continue
        if not isinstance(features, list) or len(features) != len(FEATURE_NAMES):
            continue
        try:
            vector = [float(value) for value in features]
        except (TypeError, ValueError):
            continue
        samples.append((vector, 1 if outcome in SUCCESS_OUTCOMES else 0))
    for match in matches:
        match.features = feature_vector(profile, match.job, match.fit_score)
    positive = sum(label for _, label in samples)
    negative = len(samples) - positive
    metadata = {
        "algorithm": "L2-regularized logistic regression, trained locally",
        "features": FEATURE_NAMES,
        "training_samples": len(samples),
        "positive_outcomes": positive,
        "negative_outcomes": negative,
        "minimum_samples": MINIMUM_SAMPLES,
        "status": "insufficient_data",
        "disclaimer": "A historical estimate, not a guarantee or an employer decision prediction.",
    }
    if len(samples) < MINIMUM_SAMPLES or positive < 2 or negative < 2:
        return metadata
    model = _train(samples)
    for match in matches:
        match.success_probability = round(_probability(model, match.features), 4)
        match.prediction_status = "trained_estimate"
    metadata["status"] = "trained"
    return metadata


def _standardize(samples: Sequence[Tuple[List[float], int]]) -> Tuple[List[float], List[float]]:
    dimensions = len(samples[0][0])
    means = [sum(vector[index] for vector, _ in samples) / len(samples) for index in range(dimensions)]
    scales = []
    for index, mean in enumerate(means):
        variance = sum((vector[index] - mean) ** 2 for vector, _ in samples) / len(samples)
        scales.append(max(math.sqrt(variance), 0.05))
    return means, scales


def _train(samples: Sequence[Tuple[List[float], int]]) -> Dict[str, Any]:
    means, scales = _standardize(samples)
    dimensions = len(means)
    weights = [0.0] * dimensions
    bias = 0.0
    positive = sum(label for _, label in samples)
    negative = len(samples) - positive
    for _ in range(400):
        gradients = [0.0] * dimensions
        bias_gradient = 0.0
        for vector, label in samples:
            normalized = [(value - means[index]) / scales[index] for index, value in enumerate(vector)]
            prediction = _sigmoid(bias + sum(weight * value for weight, value in zip(weights, normalized)))
            class_weight = len(samples) / (2 * (positive if label else negative))
            error = (prediction - label) * class_weight
            for index, value in enumerate(normalized):
                gradients[index] += error * value
            bias_gradient += error
        for index in range(dimensions):
            gradients[index] = gradients[index] / len(samples) + 0.08 * weights[index]
            weights[index] -= 0.15 * gradients[index]
        bias -= 0.15 * bias_gradient / len(samples)
    return {"means": means, "scales": scales, "weights": weights, "bias": bias}


def _probability(model: Dict[str, Any], vector: Sequence[float]) -> float:
    normalized = [
        (value - model["means"][index]) / model["scales"][index]
        for index, value in enumerate(vector)
    ]
    score = model["bias"] + sum(weight * value for weight, value in zip(model["weights"], normalized))
    return _sigmoid(score)


def _sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-min(value, 40)))
    exponential = math.exp(max(value, -40))
    return exponential / (1.0 + exponential)
