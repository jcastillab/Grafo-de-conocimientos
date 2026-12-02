---
name: agregar-repositorio
description: Incorpora un repositorio nuevo al grafo (clonarlo o registrar una carpeta ya presente) y verifica que quedó indexado. Úsalo cuando la persona diga que va a añadir o ha añadido más repositorios.
---

Cada subcarpeta directa de la carpeta base es un repositorio; no hay lista que
editar.

1. Si la persona ya copió o clonó la carpeta dentro de la base: `grafo actualizar`
   (incremental, solo procesa lo nuevo).
2. Si da una URL git: confirma el destino y ejecuta
   `grafo agregar <url> [--nombre carpeta]`. Clonar es una acción de red: hazla
   solo con su petición explícita.
3. Una carpeta fuera de la base no se enlaza ni copia automáticamente: pide
   moverla o copiarla dentro de la base, o usa `--base` si cambia la base.
4. Verifica: `grafo repos` debe listar el repo con archivos > 0 y `grafo buscar`
   debe devolver algo de él. Revisa `grafo verificar` filtrando por el repo
   nuevo para avisar de duplicados con los existentes.
5. Para ignorar carpetas pesadas o repos no deseados, edita `grafo.config.json`
   (`excluir_repos`, `ignorar_dirs`) y ejecuta `grafo actualizar --forzar`.
6. Resume: repos totales, repo agregado y problemas nuevos relevantes.
