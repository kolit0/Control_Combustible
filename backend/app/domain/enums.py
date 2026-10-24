"""Enumeraciones estrictas de Dominio para el inventario de Gasoil."""

from __future__ import annotations

from enum import StrEnum


class TransactionType(StrEnum):
    """Tipo de operación volumétrica sobre el tanque de reserva de Gasoil."""

    CARGA = "CARGA"
    DESCARGA = "DESCARGA"


class OperatorType(StrEnum):
    """Clasificación del responsable que ejecuta la maniobra en patio o administra el sistema."""

    OPERADOR_INTERNO = "OPERADOR_INTERNO"
    CHOFER = "CHOFER"
    ADMINISTRADOR = "ADMINISTRADOR"
