---
name: auditar-duplicados
description: Ejecuta la verificación del grafo y explica funciones, tablas, bases de datos, archivos o carpetas duplicados con acciones sugeridas. Úsalo cuando pidan detectar errores o duplicados entre repositorios.
---

1. `grafo actualizar` (o `grafo estado` si el índice es reciente) y luego
   `grafo verificar`.
2. Categorías: `funcion-redefinida` (error probable), `carpeta-duplicada`,
   `bd-duplicada`, `tabla-esquema-distinto`, `tabla-definida-varias-veces`,
   `funcion-duplicada`, `funcion-divergente`, `activo-pesado-duplicado`,
   `zip-redundante`, `archivo-ilegible`.
3. Para triar a fondo delega en el agente `auditor-duplicados` o sigue
   `agents/auditor-duplicados.md` si tu plataforma no registra agentes.
4. Presenta primero errores y avisos; los `info` son contexto (copias entre
   repos, snapshots) y no deben inflar el resumen.
5. Detalle completo en `.grafo/reporte.md` y `.grafo/reporte.json`. En CI o
   scripts, `grafo verificar --fallar-si-error` devuelve código 1 si hay errores.
