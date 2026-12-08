"""Read versioned benchmark artifacts produced by the offline evaluator."""

import csv
from dataclasses import dataclass
from io import StringIO
import json
import os
from pathlib import Path

REPORT_ROOT = Path(__file__).resolve().parents[2] / "reports"


class ReportUnavailable(ValueError):
    """A report is missing, incompatible, or only partially written."""


@dataclass(frozen=True)
class EvaluationReport:
    data: dict
    cases: list[dict]
    downloads: dict[str, bytes]

    def groups(self, suite):
        return [row for row in self.data["aggregate"] if row["suite"] == suite]


class ReportRepository:
    def __init__(self, root=None):
        self.root = Path(root or os.environ.get("WEB_REPORTS_DIR", REPORT_ROOT))

    def load(self, split, provider):
        if split not in {"development", "holdout"} or provider not in {"mock", "groq"}:
            raise ReportUnavailable("Select a supported dataset and provider.")
        stem = f"{split}-{provider}"
        names = (f"{stem}.json", f"{stem}.csv", f"{stem}-aggregate.csv")
        try:
            downloads = {name: (self.root / "phase5" / name).read_bytes() for name in names}
            data = json.loads(downloads[names[0]])
            if data["schema_version"] != 1 or data["split"] != split or data["provider"] != provider:
                raise ValueError("Unexpected report version or cohort")
            cases = list(csv.DictReader(StringIO(downloads[names[1]].decode("utf-8-sig"), newline="")))
            aggregates = list(csv.DictReader(StringIO(downloads[names[2]].decode("utf-8-sig"), newline="")))
            json_keys = [(row["suite"], row["cohort"], row["case_id"]) for row in data["results"]]
            csv_keys = [(row["suite"], row["cohort"], row["case_id"]) for row in cases]
            if json_keys != csv_keys or [
                (row["suite"], row["cohort"], str(row["count"])) for row in data["aggregate"]
            ] != [(row["suite"], row["cohort"], row["count"]) for row in aggregates]:
                raise ValueError("Report files are not from the same run")
            for row in cases:
                row["passed"] = row["passed"] == "True"
                for field in ("checks", "metrics", "observed"):
                    row[field] = json.loads(row[field] or "{}")
        except FileNotFoundError as exc:
            raise ReportUnavailable(f"{provider.title()} evaluation is not measured for {split}.") from exc
        except (OSError, TypeError, KeyError, ValueError, csv.Error) as exc:
            raise ReportUnavailable("These evaluation artifacts could not be read together. Regenerate the report.") from exc
        return EvaluationReport(data, cases, downloads)

    def historical(self):
        try:
            data = json.loads((self.root / "retrieval_benchmark.json").read_bytes())
            return data["question_count"], data["summaries"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ReportUnavailable("The historical retrieval report is unavailable.") from exc

    def historical_download(self, format):
        if format not in {"json", "csv"}:
            raise ReportUnavailable("Select a supported report format.")
        name = f"retrieval_benchmark.{format}"
        try:
            return name, (self.root / name).read_bytes()
        except OSError as exc:
            raise ReportUnavailable("The historical retrieval report is unavailable.") from exc
