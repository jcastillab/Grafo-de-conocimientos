---
name: ver-grafo
description: Genera y muestra la visualización HTML (grafo.html) de los repositorios de la carpeta base.
---

1. Ejecuta `grafo actualizar` (o `grafo actualizar --si-obsoleto 30` para no
   repetir trabajo). Genera `.grafo/grafo.html` con un nodo por repositorio,
   relaciones por evidencia verificable y vistas internas de dependencias Python.
2. Si la plataforma lo permite, abre el HTML; si no, entrega su ruta completa.
3. Para una vista mínima sin índice, `tools/generar_grafo.py <carpeta-base>`
   sigue disponible (ver README); no carga fichas ni dependencias salvo que se
   indiquen.
4. Resume los repos incluidos y la ruta. No reportes referencias a ubicaciones
   no consultadas.
