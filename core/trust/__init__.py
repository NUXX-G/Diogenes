"""Núcleo de seguridad: todo lo que decide si algo se ejecuta, y nada más.

Pequeño a propósito, para que una persona lo pueda leer entero en una tarde. Solo usa la biblioteca estándar,
`cryptography` y `pyotp`, y no importa nada del resto de Diogenes. Orden de lectura: identity → provenance → policy →
factors → approvals → limits → lock → audit → guardian. Lo que no se puede decidir es NO.
"""
