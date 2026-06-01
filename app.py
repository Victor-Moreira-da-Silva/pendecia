import os
from typing import Any

from flask import Flask, flash, render_template, request
import oracledb


app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "pendecia-dev-secret")


PATIENT_ATTENDANCE_QUERY = """
WITH sem_fechamento AS (
    SELECT
        CD_ATENDIMENTO,
        COUNT(*) QT_SEM_FECHAMENTO
    FROM HRITPRE_MED
    WHERE CD_FECHAMENTO IS NULL
    GROUP BY CD_ATENDIMENTO
),
medicacao_pendente AS (
    SELECT
        CD_ATENDIMENTO,
        COUNT(*) QT_MED_PENDENTE
    FROM SACR_PENDENCIA_SALA
    WHERE TP_SITUACAO = 'INI'
      AND TP_PEDIDO = 'MED'
    GROUP BY CD_ATENDIMENTO
)
SELECT
    a.CD_ATENDIMENTO,
    p.NM_PACIENTE,
    a.DT_ATENDIMENTO,
    NVL(sf.QT_SEM_FECHAMENTO, 0) AS QT_SEM_FECHAMENTO,
    NVL(mp.QT_MED_PENDENTE, 0) AS QT_MED_PENDENTE,
    CASE
        WHEN a.DT_ALTA IS NULL THEN 'SIM'
        ELSE 'NAO'
    END AS FALTA_ALTA
FROM ATENDIME a
JOIN PACIENTE p ON p.CD_PACIENTE = a.CD_PACIENTE
LEFT JOIN sem_fechamento sf ON sf.CD_ATENDIMENTO = a.CD_ATENDIMENTO
LEFT JOIN medicacao_pendente mp ON mp.CD_ATENDIMENTO = a.CD_ATENDIMENTO
WHERE UPPER(p.NM_PACIENTE) LIKE UPPER(:patient_name)
  AND (
      a.DT_ALTA IS NULL
      OR NVL(sf.QT_SEM_FECHAMENTO, 0) > 0
      OR NVL(mp.QT_MED_PENDENTE, 0) > 0
  )
ORDER BY a.DT_ATENDIMENTO DESC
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


def normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "cd_atendimento": row.get("CD_ATENDIMENTO"),
        "nm_paciente": row.get("NM_PACIENTE"),
        "dt_atendimento": row.get("DT_ATENDIMENTO"),
        "qt_sem_fechamento": row.get("QT_SEM_FECHAMENTO", 0),
        "qt_med_pendente": row.get("QT_MED_PENDENTE", 0),
        "falta_alta": row.get("FALTA_ALTA") == "SIM",
    }


def search_patient_attendances(patient_name: str) -> list[dict[str, Any]]:
    search_term = f"%{patient_name.strip()}%"
    with get_oracle_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(PATIENT_ATTENDANCE_QUERY, patient_name=search_term)
            columns = [column[0] for column in cursor.description]
            return [normalize_row(dict(zip(columns, row))) for row in cursor.fetchall()]


@app.route("/", methods=["GET", "POST"])
def index():
    attendances = []
    patient_name = ""

    if request.method == "POST":
        patient_name = request.form.get("patient_name", "").strip()
        if not patient_name:
            flash("Digite o nome do paciente para realizar a busca.", "warning")
        else:
            try:
                attendances = search_patient_attendances(patient_name)
                if not attendances:
                    flash("Nenhum atendimento com pendência foi encontrado.", "info")
            except Exception as exc:  # noqa: BLE001 - surface operational DB errors to the UI
                flash(str(exc), "error")

    return render_template(
        "index.html",
        attendances=attendances,
        patient_name=patient_name,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=True)
