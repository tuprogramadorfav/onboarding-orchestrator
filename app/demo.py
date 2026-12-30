"""Made-up prospects for the demo, one per scenario. app/tools.py decides what each document_id triggers."""

from typing import Any

from app import tools


def _prospect(label: str, name: str, document_id: str, product: str = "cuenta_ahorros", face_id: str | None = None):
    request = {"prospect_name": name, "document_id": document_id, "product": product, "face_id": face_id}
    return {"label": label, "request": request}


PROSPECTS: list[dict[str, Any]] = [
    _prospect("Todo en orden", "Juan Perez", "1712345678"),
    _prospect("Confianza baja, la foto coincide", "Ana Torres", tools.LOW_CONFIDENCE, face_id=tools.FACE_MATCH),
    _prospect("Confianza baja, la foto no coincide", "Luis Mora", tools.LOW_CONFIDENCE, face_id="face-other"),
    _prospect("Identidad no verificada", "Carla Ruiz", tools.NOT_VERIFIED),
    _prospect("Servicio de identidad caído", "Pedro Vega", tools.IDENTITY_DOWN),
    _prospect("Político: pide más documentos", "Elena Castro", tools.POLITICIAN, "cuenta_corriente"),
    _prospect("Riesgo alto", "Mario Leon", tools.HIGH_RISK, "tarjeta_credito"),
    _prospect("Listas de riesgo fallan y se recuperan", "Sofia Rios", tools.RISK_RECOVERS),
    _prospect("Coincidencia sin regla de documentos", "Diego Paz", tools.UNKNOWN_MATCH),
    _prospect("Identidad no verificada y riesgo alto", "Rosa Lara", tools.MANY_PROBLEMS),
]
