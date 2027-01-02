import json
import random
from pathlib import Path

import numpy as np

# Run from the repository root. Keep related template families together.
styles = {
    p.stem: json.loads(p.read_text())["meta"]["styleFamily"]
    for p in sorted(Path("templates").glob("*.json"))
}
unique = [k for k, v in styles.items() if list(styles.values()).count(v) == 1]
test = sorted(random.Random(42).sample(unique, len(styles) - 20))  # noqa: S311 - reproducible dataset split
split = dict(training=sorted(set(styles) - set(test)), held_out=test)


def data(p):
    d = json.loads(p.read_text())
    layers = [x for x in d["layers"] if x["type"] == "video_region" and "cutout" not in x]
    times = sorted({0, d["meta"]["durationMs"]} | {x["startMs"] for x in layers})
    dur = np.diff(times)
    n = len(dur)
    pos = (np.arange(n) + 0.5) / n
    multi = [int(sum(x["startMs"] <= t < x["endMs"] for x in layers) > 1) for t in times[:-1]]
    x = np.stack(
        [
            np.ones(n),
            pos,
            pos**2,
            pos**3,
            np.arange(n) == 0,
            np.arange(n) == n - 1,
            np.cos(pos * 4 * np.pi),
        ],
        1,
    )
    return x, np.stack([dur / dur.mean(), multi], 1)


def train(paths):
    xy = [data(p) for p in paths]
    w = np.linalg.solve(
        sum(x.T @ x / len(x) for x, y in xy) + np.eye(7) * 0.04,
        sum(x.T @ y / len(x) for x, y in xy),
    )
    return w, sum(len(x) for x, y in xy)


tr = [Path("templates") / (k + ".json") for k in split["training"]]
te = [Path("templates") / (k + ".json") for k in split["held_out"]]
w, n = train(tr)
res = []
for p in te:
    x, y = data(p)
    pred = x @ w
    res.append(
        [
            abs(y[:, 0] - 1).mean(),
            abs(y[:, 0] - pred[:, 0] / pred[:, 0].mean()).mean(),
            ((y[:, 1] - pred[:, 1]) ** 2).mean(),
        ]
    )
paths = (
    tr
    + te
    + [p for p in sorted(Path("build/japan-trip").glob("*/project.json")) if "03-v2" not in str(p)]
    + list(Path("build/japan-trip").glob("v2-reference-corrected.json"))
)
w, total = train(paths)
result = dict(
    train_intervals=n,
    eval_mean=np.mean(res, 0).tolist(),
    final_examples=len(paths),
    final_intervals=total,
    weights=w.tolist(),
)
print(json.dumps(result, indent=2))
