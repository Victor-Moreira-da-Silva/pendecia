import os
from typing import Any

from flask import Flask, flash, render_template, request
import oracledb


app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "pendecia-dev-secret")

RESULTS_PER_PAGE = 20


PRESCRIPTIONS_WITHOUT_CLOSING_QUERY = """
    SELECT
        CD_ATENDIMENTO,
        COUNT(*) QT_SEM_FECHAMENTO
    FROM HRITPRE_MED
    WHERE CD_FECHAMENTO IS NULL
    GROUP BY CD_ATENDIMENTO
"""

PENDING_MEDICATION_QUERY = """
    SELECT
        CD_ATENDIMENTO,
        COUNT(*) QT_MED_PENDENTE
    FROM SACR_PENDENCIA_SALA
    WHERE TP_SITUACAO = 'INI'
      AND TP_PEDIDO = 'MED'
    GROUP BY CD_ATENDIMENTO
"""


MEDICAL_DISCHARGE_QUERY = """
SELECT
    CD_ATENDIMENTO,
    DT_ALTA_MEDICA,
    HR_ALTA_MEDICA,
    NM_USUARIO_ALTA_MEDICA
FROM ATENDIME
WHERE CD_ATENDIMENTO = :CD_ATENDIMENTO
"""

DISCHARGE_QUERY = """
SELECT
    CD_ATENDIMENTO,
    DT_ALTA,
    HR_ALTA,
    NM_USUARIO_ALTA
FROM ATENDIME
WHERE CD_ATENDIMENTO = :CD_ATENDIMENTO
"""

PRESCRIPTION_ITEMS_QUERY = """
SELECT
    I.CD_ITPRE_MED,
    I.DS_ITPRE_MED,
    I.DH_INICIAL,
    I.DH_FINAL,
    I.TP_SITUACAO,
    I.SN_CANCELADO
FROM ITPRE_MED I
WHERE I.CD_PRE_MED = :CD_PRE_MED
ORDER BY I.DH_INICIAL DESC
"""

MEDICATION_CHECKS_QUERY = """
SELECT
    H.CD_ATENDIMENTO,
    H.CD_ITPRE_MED,
    H.DH_MEDICACAO,
    H.CD_FECHAMENTO,
    H.QT_ADMINISTRADA
FROM HRITPRE_MED H
WHERE H.CD_ATENDIMENTO = :CD_ATENDIMENTO
ORDER BY H.DH_MEDICACAO
"""

ATTENDANCE_CHECKING_SUMMARY_QUERY = """
SELECT
    A.CD_ATENDIMENTO,
    A.DT_ALTA_MEDICA,
    A.DT_ALTA,
    COUNT(DISTINCT H.CD_ITPRE_MED) QT_ITENS_MEDICACAO,
    SUM(
        CASE
            WHEN H.CD_FECHAMENTO IS NULL THEN 1
            ELSE 0
        END
    ) QT_SEM_CHECAGEM
FROM ATENDIME A
LEFT JOIN HRITPRE_MED H
    ON H.CD_ATENDIMENTO = A.CD_ATENDIMENTO
WHERE A.CD_ATENDIMENTO = :CD_ATENDIMENTO
GROUP BY
    A.CD_ATENDIMENTO,
    A.DT_ALTA_MEDICA,
    A.DT_ALTA
"""

PATIENT_ATTENDANCE_QUERY = f"""
WITH sem_fechamento AS (
{PRESCRIPTIONS_WITHOUT_CLOSING_QUERY}
),
medicacao_pendente AS (
{PENDING_MEDICATION_QUERY}
)
SELECT
    a.CD_ATENDIMENTO,
    p.CD_PACIENTE,
    p.NM_PACIENTE,
    a.DT_ATENDIMENTO,
    NVL(sf.QT_SEM_FECHAMENTO, 0) AS QT_SEM_FECHAMENTO,
    NVL(mp.QT_MED_PENDENTE, 0) AS QT_MED_PENDENTE,
    CASE
        WHEN a.DT_ALTA IS NULL THEN 'SIM'
        ELSE 'NAO'
    END AS FALTA_ALTA,
    (
        NVL(sf.QT_SEM_FECHAMENTO, 0)
        + NVL(mp.QT_MED_PENDENTE, 0)
        + CASE WHEN a.DT_ALTA IS NULL THEN 1 ELSE 0 END
    ) AS QT_PENDENCIAS
FROM ATENDIME a
JOIN PACIENTE p
    ON p.CD_PACIENTE = a.CD_PACIENTE
LEFT JOIN sem_fechamento sf
    ON sf.CD_ATENDIMENTO = a.CD_ATENDIMENTO
LEFT JOIN medicacao_pendente mp
    ON mp.CD_ATENDIMENTO = a.CD_ATENDIMENTO
WHERE {{patient_name_filter}}
ORDER BY
    QT_PENDENCIAS DESC,
    a.DT_ATENDIMENTO DESC
"""


ORACLE_CLIENT_DIR = os.getenv(
    "ORACLE_CLIENT_DIR",
    r"C:\Oracle\instantclient\instantclient_23_0"
)

ORACLE_USER = os.getenv("ORACLE_USER", "soleitura")
ORACLE_PASSWORD = os.getenv("ORACLE_PASSWORD", "soleituraa")

ORACLE_DSN = os.getenv(
    "ORACLE_DSN",
    "dbprd.7141.cloudmv.com.br:1521/PRD7141.db7141.mv7141vcn.oraclevcn.com"
)

try:
    oracledb.init_oracle_client(lib_dir=ORACLE_CLIENT_DIR)
except Exception:
    pass


def get_oracle_connection():
    return oracledb.connect(
        user=ORACLE_USER,
        password=ORACLE_PASSWORD,
        dsn=ORACLE_DSN
    )
def format_value(value: Any) -> Any:
    if value is None:
        return "-"
    if hasattr(value, "strftime"):
        return value.strftime("%d/%m/%Y %H:%M")
    return value


app.jinja_env.filters["format_value"] = format_value


def rows_as_dicts(cursor) -> list[dict[str, Any]]:
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def normalize_detail_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {key.lower(): value for key, value in row.items()}


def normalize_detail_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{key.lower(): value for key, value in row.items()} for row in rows]

def pending_processes(row: dict[str, Any]) -> list[str]:
    processes = []
    if row.get("QT_SEM_FECHAMENTO", 0):
        processes.append(
            f"Prescrição sem fechamento ({row.get('QT_SEM_FECHAMENTO', 0)})"
        )
    if row.get("QT_MED_PENDENTE", 0):
        processes.append(
            f"Medicação pendente ({row.get('QT_MED_PENDENTE', 0)})"
        )
    if row.get("FALTA_ALTA") == "SIM":
        processes.append("Falta alta")
    return processes


def normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "cd_atendimento": row.get("CD_ATENDIMENTO"),
        "cd_paciente": row.get("CD_PACIENTE"),
        "nm_paciente": row.get("NM_PACIENTE"),
        "dt_atendimento": row.get("DT_ATENDIMENTO"),
        "qt_sem_fechamento": row.get("QT_SEM_FECHAMENTO", 0),
        "qt_med_pendente": row.get("QT_MED_PENDENTE", 0),
        "qt_pendencias": row.get("QT_PENDENCIAS", 0),
        "falta_alta": row.get("FALTA_ALTA") == "SIM",
        "processos_pendentes": pending_processes(row),
    }

def normalize_patient_search_term(patient_name: str) -> str:
    return " ".join(patient_name.upper().split())


def build_exact_patient_name_filter(patient_name: str) -> tuple[str, dict[str, str]]:
    return (
        "UPPER(TRIM(REGEXP_REPLACE(p.NM_PACIENTE, '[[:space:]]+', ' '))) "
        "= :exact_patient_name",
        {"exact_patient_name": normalize_patient_search_term(patient_name)},
    )

def build_patient_name_filter(patient_name: str) -> tuple[str, dict[str, str]]:
    terms = [term for term in patient_name.upper().split() if len(term) >= 2]
    if not terms:
        return "UPPER(p.NM_PACIENTE) LIKE :patient_name_0", {
            "patient_name_0": f"%{patient_name.strip().upper()}%"
        }

    filters = []
    params = {}
    for index, term in enumerate(terms):
        param_name = f"patient_name_{index}"
        filters.append(f"UPPER(p.NM_PACIENTE) LIKE :{param_name}")
        params[param_name] = f"%{term}%"

    return " OR ".join(filters), params


def execute_patient_attendance_search(
    cursor: Any,
    patient_name_filter: str,
    params: dict[str, str],
) -> list[dict[str, Any]]:
    query = PATIENT_ATTENDANCE_QUERY.format(
        patient_name_filter=patient_name_filter,
    )
    cursor.execute(query, params)
    return [normalize_row(row) for row in rows_as_dicts(cursor)]


def search_patient_attendances(patient_name: str) -> tuple[list[dict[str, Any]], str]:
    exact_filter, exact_params = build_exact_patient_name_filter(patient_name)
    similar_filter, similar_params = build_patient_name_filter(patient_name)

    with get_oracle_connection() as connection:
        with connection.cursor() as cursor:
            exact_attendances = execute_patient_attendance_search(
                cursor,
                exact_filter,
                exact_params,
            )
            if exact_attendances:
                return exact_attendances, "exact"

            return (
                execute_patient_attendance_search(
                    cursor,
                    similar_filter,
                    similar_params,
                ),
                "similar",
            )


def paginate_attendances(
    attendances: list[dict[str, Any]],
    page: int,
) -> dict[str, Any]:
    total = len(attendances)
    total_pages = max((total + RESULTS_PER_PAGE - 1) // RESULTS_PER_PAGE, 1)
    current_page = min(max(page, 1), total_pages)
    start = (current_page - 1) * RESULTS_PER_PAGE
    end = start + RESULTS_PER_PAGE

    return {
        "items": attendances[start:end],
        "page": current_page,
        "per_page": RESULTS_PER_PAGE,
        "total_pages": total_pages,
        "total": total,
        "start": start + 1 if total else 0,
        "end": min(end, total),
        "has_previous": current_page > 1,
        "has_next": current_page < total_pages,
        "previous_page": current_page - 1,
        "next_page": current_page + 1,
    }

def summarize_attendances(attendances: list[dict[str, Any]]) -> dict[str, int]:
    with_pending = sum(1 for attendance in attendances if attendance["qt_pendencias"])
    patient_codes = {
        attendance["cd_paciente"]
        for attendance in attendances
        if attendance.get("cd_paciente") is not None
    }
    return {
        "total": len(attendances),
        "with_pending": with_pending,
        "without_pending": len(attendances) - with_pending,
        "patients": len(patient_codes),
    }


def fetch_one(cursor, query: str, **params: Any) -> dict[str, Any] | None:
    cursor.execute(query, params)
    rows = rows_as_dicts(cursor)
    if not rows:
        return None
    return normalize_detail_row(rows[0])


def fetch_all(cursor, query: str, **params: Any) -> list[dict[str, Any]]:
    cursor.execute(query, params)
    return normalize_detail_rows(rows_as_dicts(cursor))


def get_attendance_details(
    cd_atendimento: int,
    cd_pre_med: int | None = None,
) -> dict[str, Any]:
    with get_oracle_connection() as connection:
        with connection.cursor() as cursor:
            details = {
                "medical_discharge": fetch_one(
                    cursor,
                    MEDICAL_DISCHARGE_QUERY,
                    CD_ATENDIMENTO=cd_atendimento,
                ),
                "discharge": fetch_one(
                    cursor,
                    DISCHARGE_QUERY,
                    CD_ATENDIMENTO=cd_atendimento,
                ),
                "checking_summary": fetch_one(
                    cursor,
                    ATTENDANCE_CHECKING_SUMMARY_QUERY,
                    CD_ATENDIMENTO=cd_atendimento,
                ),
                "medication_checks": fetch_all(
                    cursor,
                    MEDICATION_CHECKS_QUERY,
                    CD_ATENDIMENTO=cd_atendimento,
                ),
                "prescription_items": [],
            }

            if cd_pre_med is not None:
                details["prescription_items"] = fetch_all(
                    cursor,
                    PRESCRIPTION_ITEMS_QUERY,
                    CD_PRE_MED=cd_pre_med,
                )

            return details


@app.route("/", methods=["GET", "POST"])
def index():
    attendances = []
    visible_attendances = []
    summary = summarize_attendances(attendances)
    pagination = paginate_attendances(attendances, 1)
    patient_name = ""
    match_type = ""

    if request.method == "POST":
        patient_name = request.form.get("patient_name", "").strip()
        page = 1
    else:
        patient_name = request.args.get("patient_name", "").strip()
        try:
            page = int(request.args.get("page", "1"))
        except ValueError:
            page = 1

    if patient_name:
        try:
            attendances, match_type = search_patient_attendances(patient_name)
            summary = summarize_attendances(attendances)
            pagination = paginate_attendances(attendances, page)
            visible_attendances = pagination["items"]
            if not attendances:
                flash(
                    "Nenhum atendimento foi encontrado para esse nome ou nomes similares.",
                    "info",
                )
            elif match_type == "similar":
                flash(
                    "Nenhum nome exato foi encontrado. Exibindo nomes similares.",
                    "info",
                )
        except Exception as exc:  # noqa: BLE001 - surface operational DB errors to the UI
            flash(str(exc), "error")
    elif request.method == "POST":
        flash("Digite o nome do paciente para realizar a busca.", "warning")

    return render_template(
        "index.html",
        attendances=visible_attendances,
        summary=summary,
        patient_name=patient_name,
        match_type=match_type,
        pagination=pagination,
    )

@app.route("/atendimento/<int:cd_atendimento>")
def attendance_detail(cd_atendimento: int):
    cd_pre_med = request.args.get("cd_pre_med", "").strip()
    cd_pre_med_value = None

    if cd_pre_med:
        try:
            cd_pre_med_value = int(cd_pre_med)
        except ValueError:
            flash("Informe um código de prescrição válido.", "warning")

    try:
        details = get_attendance_details(cd_atendimento, cd_pre_med_value)
    except Exception as exc:  # noqa: BLE001 - surface operational DB errors to the UI
        flash(str(exc), "error")
        details = {
            "medical_discharge": None,
            "discharge": None,
            "checking_summary": None,
            "medication_checks": [],
            "prescription_items": [],
        }

    return render_template(
        "attendance_detail.html",
        cd_atendimento=cd_atendimento,
        cd_pre_med=cd_pre_med,
        details=details,
    )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=True)
