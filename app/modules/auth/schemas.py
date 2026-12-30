"""Esquemas de entrada y salida del módulo de acceso."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class CredencialesEntrada(BaseModel):
    usuario: str = Field(min_length=3, max_length=60)
    clave: str = Field(min_length=1, max_length=200)
    solo_cookie: bool = Field(
        default=False,
        description="Si es verdadero, la respuesta NO incluye el token: la sesión viaja solo "
                    "en la cookie HttpOnly. Es lo que usa el navegador, porque un token en "
                    "memoria de JavaScript sería robable si existiera una inyección, y la "
                    "cookie no lo es. Los clientes que no son navegador lo dejan en falso "
                    "para recibir el token y usarlo en el encabezado Authorization.",
    )

    @field_validator("usuario")
    @classmethod
    def _usuario_a_minusculas(cls, valor: str) -> str:
        """El nombre no distingue mayúsculas: quien escribe «Admin» busca la cuenta «admin»."""
        return valor.strip().lower()


class RolSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    descripcion: str | None = None
    permisos: list[str] = []
    del_sistema: bool = False

    # Alcance derivado de los permisos, para mostrarlo sin interpretarlos
    pantallas: dict[str, str] = {}
    alcance: dict[str, list[str]] = {}
    # Si el usuario que consulta puede modificarlo, y por qué no si no puede. Se resuelve
    # en el servidor para que la interfaz no reimplemente las reglas y se desincronice.
    editable: bool = True
    motivo_no_editable: str | None = None

class UsuarioSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    usuario: str
    nombre: str
    correo: str | None = None
    cargo: str | None = None
    activo: bool
    debe_cambiar_clave: bool
    ultimo_acceso: datetime | None = None
    area_id: int | None = None
    roles: list[RolSalida] = []

    # Procedencia de la cuenta: «local» si nació acá, «entra» si la gobierna el directorio
    # corporativo. La interfaz lo necesita para no ofrecer «restablecer contraseña» sobre una
    # cuenta que no tiene contraseña en este sistema.
    origen: str = "local"
    entra_upn: str | None = None
    sincronizado_en: datetime | None = None


class SesionSalida(BaseModel):
    token: str | None = None
    expira_en: datetime
    debe_cambiar_clave: bool
    usuario: UsuarioSalida
    permisos: list[str]


class UsuarioCrear(BaseModel):
    usuario: str = Field(
        min_length=3, max_length=60, pattern=r"^[A-Za-z0-9._-]+$",
        description="Se guarda en minúsculas. «Ana.Torres» y «ana.torres» son la misma cuenta: "
                    "distinguirlas produciría dos personas con el mismo nombre y nadie sabría "
                    "cuál es cuál.",
    )

    @field_validator("usuario")
    @classmethod
    def _a_minusculas(cls, valor: str) -> str:
        return valor.strip().lower()
    nombre: str = Field(min_length=3, max_length=160)
    clave: str = Field(min_length=8, max_length=200)
    correo: EmailStr | None = None
    cargo: str | None = Field(default=None, max_length=160)
    area_id: int | None = None
    roles: list[int] = Field(default_factory=list, description="Identificadores de rol")
    debe_cambiar_clave: bool = True


class UsuarioActualizar(BaseModel):
    nombre: str | None = Field(default=None, min_length=3, max_length=160)
    correo: EmailStr | None = None
    cargo: str | None = Field(default=None, max_length=160)
    area_id: int | None = None
    roles: list[int] | None = None
    activo: bool | None = None


class CambioClave(BaseModel):
    # La longitud mínima la impone la política (PASSWORD_MIN_LEN), no Pydantic: así
    # el rechazo sale en español con el detalle exacto («Debe tener al menos 10…»).
    clave_actual: str = Field(min_length=1, max_length=200)
    clave_nueva: str = Field(min_length=1, max_length=200)


class RestablecerClave(BaseModel):
    clave_nueva: str = Field(min_length=1, max_length=200)
    exigir_cambio: bool = True


class RolCrear(BaseModel):
    nombre: str = Field(min_length=3, max_length=80)
    descripcion: str | None = None
    permisos: list[str] = Field(default_factory=list)
    pantallas: dict[str, str] | None = Field(
        default=None,
        description="Alternativa a «permisos»: asocia cada pantalla con «lectura», "
                    "«escritura» o «ninguno». La escritura arrastra la lectura.",
    )


class RolActualizar(BaseModel):
    nombre: str | None = Field(default=None, min_length=3, max_length=80)
    descripcion: str | None = None
    permisos: list[str] | None = None
    pantallas: dict[str, str] | None = None
