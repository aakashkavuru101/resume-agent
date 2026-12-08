import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import utc_now


class ExportError(Exception):
    pass


def _value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    text = ILLEGAL_CHARACTERS_RE.sub("", str(value))[:32767]
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _reports(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    reports = list(data.get("reports") or [])
    last = data.get("last_report")
    if last and not any(row.get("report_id") == last.get("report_id") for row in reports):
        reports.append(last)
    return sorted(reports, key=lambda row: (row.get("generated_at", ""), row.get("report_id", "")))


def _manual_notes(path: Path) -> Dict[str, str]:
    if not path.exists():
        return {}
    try:
        workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
        if "Jobs" not in workbook.sheetnames:
            return {}
        sheet = workbook["Jobs"]
        rows = sheet.iter_rows(values_only=True)
        headers = list(next(rows, []))
        if "Job ID" not in headers or "Manual Notes" not in headers:
            return {}
        id_index = headers.index("Job ID")
        notes_index = headers.index("Manual Notes")
        notes = {}
        for row in rows:
            if row[id_index] and row[notes_index]:
                notes[str(row[id_index])] = str(row[notes_index])
        workbook.close()
        return notes
    except Exception as exc:
        raise ExportError("Cannot read the existing master workbook; it was not replaced: {}".format(exc)) from exc


def _write_sheet(workbook: Workbook, name: str, headers: List[str], rows: List[List[Any]], widths: Dict[str, int]) -> None:
    sheet = workbook.create_sheet(name)
    sheet.append(headers)
    for row in rows:
        sheet.append([_value(value) for value in row])
    fill = PatternFill("solid", fgColor="1F4E78")
    for cell in sheet[1]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = fill
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    for index, header in enumerate(headers, 1):
        sheet.column_dimensions[get_column_letter(index)].width = widths.get(header, 18)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def export_master(data: Dict[str, Any], path: Path) -> Dict[str, Any]:
    reports = _reports(data)
    if not reports:
        raise ExportError("No reports to export. Run the agent first.")
    path = path.expanduser()
    notes = _manual_notes(path)
    master: Dict[str, Dict[str, Any]] = {}
    history_rows: List[List[Any]] = []
    run_rows: List[List[Any]] = []
    for report in reports:
        report_id = report.get("report_id", "")
        generated_at = report.get("generated_at", "")
        matches = report.get("matches", [])
        learning = report.get("learning", {})
        run_rows.append([
            report_id, generated_at, report.get("provider", ""), report.get("browser", ""), len(matches),
            learning.get("status", ""), learning.get("training_samples", 0), learning.get("positive_outcomes", 0),
            learning.get("negative_outcomes", 0), "\n".join(report.get("warnings", [])),
        ])
        for match in matches:
            job = match.get("job", {})
            identifier = job.get("id", "")
            if not identifier:
                continue
            row = master.setdefault(identifier, {
                "job": job, "first_seen": generated_at, "report_ids": [], "seen": 0,
            })
            row["job"] = job
            row["match"] = match
            row["last_seen"] = generated_at
            row["provider"] = report.get("provider", "")
            row["seen"] += 1
            if report_id not in row["report_ids"]:
                row["report_ids"].append(report_id)
            history_rows.append([
                report_id, generated_at, identifier, job.get("title", ""), job.get("company", ""),
                match.get("fit_score", 0), match.get("tier", ""), "\n".join(match.get("reasons", [])),
                "\n".join(match.get("gaps", [])), match.get("success_probability"), match.get("prediction_status", ""),
                report.get("provider", ""),
            ])
    job_rows = []
    for identifier, row in sorted(master.items(), key=lambda item: item[1]["job"].get("company", "")):
        job = row["job"]
        match = row["match"]
        job_rows.append([
            identifier, row["first_seen"], row["last_seen"], row["seen"], ", ".join(row["report_ids"]),
            job.get("source", ""), job.get("company", ""), job.get("title", ""), job.get("url", ""),
            job.get("description", ""), match.get("fit_score", 0), match.get("tier", ""),
            "\n".join(match.get("reasons", [])), "\n".join(match.get("gaps", [])),
            match.get("success_probability"), match.get("prediction_status", ""), row.get("provider", ""),
            notes.get(identifier, ""),
        ])
    feedback_rows = [
        [row.get("recorded_at", ""), row.get("job_id", ""), row.get("url", ""), row.get("outcome", ""), row.get("notes", "")]
        for row in data.get("feedback", [])
    ]
    workbook = Workbook()
    workbook.remove(workbook.active)
    _write_sheet(workbook, "Read Me", ["Field", "Value"], [
        ["Purpose", "Cumulative Japanese job-search master workbook"],
        ["Exported at", utc_now()],
        ["Update policy", "Updated only when the user runs update-master or says 'update master sheet'."],
        ["Confidentiality", "This XLSX is not encrypted. Resume and profile fields are not exported."],
        ["Jobs", "Latest details per job, with first/last seen dates and report IDs."],
        ["Run History", "Ranking and prediction values for every job in every exported run."],
        ["Manual Notes", "Existing values in this column are preserved during later exports."],
    ], {"Field": 24, "Value": 100})
    _write_sheet(workbook, "Jobs", [
        "Job ID", "First Seen", "Last Seen", "Times Seen", "Report IDs", "Source", "Company", "Title", "URL",
        "Description", "Fit Score", "Tier", "Fit Reasons", "Gaps", "Success Probability", "Prediction Status",
        "Provider", "Manual Notes",
    ], job_rows, {"Job ID": 20, "First Seen": 26, "Last Seen": 26, "Report IDs": 35, "Source": 24, "Company": 30,
                  "Title": 48, "URL": 55, "Description": 90, "Fit Reasons": 55, "Gaps": 55, "Manual Notes": 45})
    _write_sheet(workbook, "Run History", [
        "Report ID", "Generated At", "Job ID", "Title", "Company", "Fit Score", "Tier", "Fit Reasons", "Gaps",
        "Success Probability", "Prediction Status", "Provider",
    ], history_rows, {"Report ID": 24, "Generated At": 26, "Job ID": 20, "Title": 48, "Company": 30,
                      "Fit Reasons": 55, "Gaps": 55})
    _write_sheet(workbook, "Runs", [
        "Report ID", "Generated At", "Provider", "Browser", "Job Count", "Learning Status", "Training Samples",
        "Positive Outcomes", "Negative Outcomes", "Warnings",
    ], run_rows, {"Report ID": 24, "Generated At": 26, "Warnings": 80})
    _write_sheet(workbook, "Feedback", ["Recorded At", "Job ID", "URL", "Outcome", "Notes"], feedback_rows,
                 {"Recorded At": 26, "Job ID": 20, "URL": 55, "Notes": 70})
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=".master-jobs-", suffix=".xlsx", dir=str(path.parent))
    os.close(descriptor)
    try:
        workbook.save(temporary)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception as exc:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise ExportError("Cannot write the master workbook: {}".format(exc)) from exc
    return {"path": str(path), "jobs": len(job_rows), "runs": len(run_rows), "history_rows": len(history_rows),
            "feedback_rows": len(feedback_rows), "exported_at": utc_now()}
