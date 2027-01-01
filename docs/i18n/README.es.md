<img src="../assets/banner.svg" alt="¿Quién habló sin citar una fuente?" width="100%">

# Gungye Wiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | **Español** | [Deutsch](README.de.md) · [Sitio de documentación](https://ko-itbuddy.github.io/gungye-wiki/es/)

> **¿Quién habló sin citar una fuente?**

Los hechos verificados van acompañados de sus fuentes. Las conjeturas sin respaldo llevan la etiqueta `heuristic`.

Los agentes de IA olvidan las decisiones de ayer cada vez que se reinicia o resume el chat, enlazan nombres parecidos por suposición y queman tokens toda la noche repitiendo los mismos errores. Las wikis manuales envejecen al día siguiente, y las wikis en la nube obligan a subir repositorios privados a terceros.

**Gungye Wiki** es una **base de conocimiento KAG local (generación aumentada con conocimiento, anclaje anti-alucinaciones) que conecta código multirrepositorio, documentos, tickets, pantallas y registros de trabajo mediante análisis estático, fijando cada respuesta a `archivo:línea` y hash de commit**. Sin servidores, sin BD vectorial y sin claves API obligatorias (el clasificador opcional de bajo coste Jev solo se permite por defecto en wikis públicas; las wikis privadas personales requieren opt-in explícito del usuario y `deny_kbs` bloquea siempre las de empresa). Lo no verificado queda marcado como `미확인` (sin verificar).

<!-- release-overview:start -->
## Cuatro pasos para comprobar la evidencia

1. **«¿Quién se atrevió a afirmar un hecho sin citar su fuente?»** `gye answer` adjunta el archivo, la línea y el commit de cada hecho verificado.
2. **«¡Esta respuesta está llena de demonios, alucinaciones y conjeturas!»** Las afirmaciones sin respaldo se marcan como `heuristic` o sin verificar.
3. **«¡Mi arte de leer la mente, gye check, revela que el código fuente ya cambió!»** `gye check` compara el SHA registrado con la fuente actual y avisa de los cambios.
4. **«¡Que nadie corone su propia afirmación como hecho! ¡Llamad al revisor independiente!»** Un revisor independiente intenta refutar la afirmación con la fuente antes de validarla.

## Migración a 0.10.0 e instalación de la CLI

`anc` se ha retirado y no tiene shim de compatibilidad. Usa `gye`. `gye setup` elimina automáticamente el antiguo `~/.local/bin/anc` (`anc.cmd` en Windows) si lleva `LEGACY_SHIM_MARK`, y conserva los ejecutables ajenos. Si existe la carpeta de configuración anterior y falta la nueva, te indica que copies solo los archivos que existan a `~/.config/gungye-wiki/`; crea la carpeta nueva con modo 700 y los archivos con modo 600. El repositorio es `ko-itbuddy/gungye-wiki`, el paquete Python es `gungye_wiki/`, las variables llevan el prefijo `GUNGYE_WIKI_*` y el comando es `gye`. Los archivos `kb.toml`, `kag.yaml` y `sqldump-6` siguen siendo compatibles.

Conserva el programa anterior hasta migrar y verificar la comprobación de push de cada wiki. Vincula el registro de trabajo existente y reinstala los servidores de lenguaje que necesites. Consulta la [guía de actualización](../guide/en/update.md#from-095-to-0100), que incluye los pasos para wikis compartidas.

Elige el comando de instalación para tu sistema o gestor de paquetes.

npm ejecuta `gye` si está en PATH. Si no, usa `uvx`, que requiere tener uv instalado.

```sh
uv tool install gungye-wiki
pipx install gungye-wiki
npm i -g gungye-wiki
npx gungye-wiki --version
brew install ko-itbuddy/tap/gungye-wiki
scoop bucket add gungye-wiki https://github.com/ko-itbuddy/scoop-bucket && scoop install gungye-wiki
```

La instalación con WinGet estará disponible cuando el paquete se publique en el catálogo de la comunidad. Consulta [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575) para seguir su estado.

```sh
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

```powershell
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
```

## Novedades de v0.10.0

- **Primera fase.** Lectura de código en varios puntos, Java Lombok, vista de citas refutadas, relaciones con clones ausentes, Lua/Luau (`luau-lsp`), adaptador para Roblox, documentos `.hwp` y `.apkg`, y Git nativo en macOS.
- **Segunda fase.** Acelerador Rust opcional `gungye_wiki_rs`, volcado comprimido `sqldump-6` fusionable con Git, comprobación ligera con `init --ci`, sincronización manual y sin conexión, `cache stats` y `cache prune`, `words --export`, avisos de commits solo locales (C8), adaptadores de Roblox y Unity 6, decisiones sustituidas y búsqueda con prioridad a guías, rutas de plantillas del servidor y comentarios admitidos como evidencia.
- **Tercera fase.** `LazySourceCache` abre fuentes bajo demanda y permite responder cuando algunas son inaccesibles (#567). Incorpora `job`, `topic` y relaciones de brokers, middleware, rutinas SQL y DDL de ORM, además de `packs/marketing`, `ops_facts`, MCP de Jira/Confluence de solo lectura, Amplitude y Braze (#568, #135, #182).
- **Tercera fase · Búsqueda y colaboración.** Términos de búsqueda para grupos (#51), detección de conflictos entre habilidades y lecciones, nodos de flujo y cinco habilidades nuevas (20 públicas, #107, #570, #294, #342), traspaso con context-pack, paginación JSON canónica, cursor `--after` que resuelve `former_name` (#105, #138), diagnóstico SemVer 2.0.0 de herramientas complementarias (#130), correcciones de empaquetado y desinstalación (#96, #220), y ventana nativa en Rust para revisión humana (#275).
<!-- release-overview:end -->

## Empieza en 60 segundos — Instalación automática, actualización y desinstalación limpia (Claude Code · Codex · Antigravity)

Un solo comando instala `gye` y detecta automáticamente **Claude Code (`claude`), Codex CLI (`codex`) y Antigravity (`agy`)** ya inicializados en tu equipo, configurando las **20 skills, 5 hooks, subagentes e instrucciones** de una vez (aprueba `/hooks` una vez en Codex y reinicia cada herramienta de IA).

```sh
# macOS y Linux (CLI + plugins, skills y hooks de Claude Code, Codex y Antigravity)
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh

# Windows (PowerShell)
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex

# Instalar paquetes de análisis una vez
gye install parsers --yes
```

Gestiona todos los plugins, skills y hooks con tres comandos:

```sh
gye self plugins --yes        # detecta y sincroniza plugins/skills/hooks de claude, codex y agy
gye self update               # actualiza CLI + plugins/hooks de todas las IA + hooks pre-push de wikis
gye self uninstall --dry-run  # vista previa conservando KBs, @work y repos GitHub (--yes desinstala)
```

**Prompts listos para copiar y pegar a tu IA**

| Objetivo | Prompt |
|---|---|
| **Instalar y configurar** | `Ejecuta "curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh \| sh" en macOS/Linux (o "irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 \| iex" en Windows) para configurar automáticamente Gungye Wiki y los plugins, skills y hooks de Claude Code, Codex y Antigravity; luego ejecuta "gye install parsers --yes" y "gye doctor --no-lsp".` |
| **Actualizar todo** | `Ejecuta "gye self update" y "gye doctor --no-lsp" para actualizar Gungye Wiki y los plugins, skills y hooks de todas las herramientas de IA detectadas (Claude Code, Codex, Antigravity), e informa los códigos de salida.` |
| **Desinstalar limpio** | `Ejecuta primero "gye self uninstall --dry-run" para mostrar qué se eliminará y confirmar que mis KBs, registros @work y repos GitHub quedan intactos; tras mi confirmación, ejecuta "gye self uninstall --yes".` |

<details>
<summary><b>Instalación manual por herramienta (solo plugin)</b></summary>

```sh
# Claude Code
claude plugin marketplace add ko-itbuddy/gungye-wiki
claude plugin install gungye-wiki@gungye-wiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/gungye-wiki
codex plugin add gungye-wiki@gungye-wiki-marketplace

# Antigravity (agy) y Gemini CLI (carpeta descomprimida)
agy plugin install <folder>
gemini extensions install <folder>
```

</details>

Más detalles en [Instalar, actualizar y desinstalar (EN)](../guide/en/install.md#install-as-an-ai-plugin) y [Guía de hooks, skills y prompts (EN)](../guide/en/hooks-and-prompts.md).

**Dos formas de uso**

| | Cómo se abre | Cuándo usarla |
|---|---|---|
| Sesión de colaboración | `gye claude` / `gye codex` / `gye agy` | Para crear, modificar o revisar un wiki |
| Plugin | Inicia tu herramienta de IA como siempre, en la carpeta donde trabajas | Para consultar un wiki o anotar algo mientras trabajas en tu código |

La sesión de colaboración se explica en [Abrir una herramienta de IA en la carpeta de Gungye Wiki (EN)](../guide/en/open-ai.md).

<details>
<summary><b>Probar el ejemplo de la tienda sin IA (5 minutos)</b></summary>

```sh
git clone https://github.com/ko-itbuddy/gungye-wiki.git
cd gungye-wiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

`examples/shop` es una tienda ficticia en coreano («¿Dónde se comprueba el plazo de reembolso?»). `answer.py` no usa IA y devuelve 5 partes: **1. Resumen / 2. Tabla de evidencia / 3. Relaciones / 4. Extractos / 5. Sin verificar y avisos**. La IA conserva intactas las etiquetas (`[confirmed:model]`, `[heuristic:미확인]`) y las referencias `archivo:línea`.

</details>

## Pilar 1 · De pantalla a tabla, impacto y enlaces entre wikis

```sh
gye answer "check_refund_window 지우면 어디가 깨져?"
gye answer "orders 테이블 바꾸면 뭐 봐야 해?"
gye map --follow orders.receiver_name
gye answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
gye answer --every-kb "환불 규정이 뭐야?"
gye link add rule.refund_api team-docs rule.refund_policy --rel refers_to
```

- **Pantalla → API → función → tabla:** rastrea cada salto con archivo, línea y commit (recuperación híbrida / recorrido de grafo estático).
- **Relaciones directas y puntos de entrada (`1a`)**. Muestra todas las relaciones del primer salto y las pantallas, API y tareas por las que se llega al elemento.
- **Radio de impacto (`1b`), `CRUD` y `NULL` (`1c`):** grafo de impacto entre repos (radio de explosión) que detecta pantallas, APIs, tareas y colas afectadas y el flujo de valores vacíos.
- **Informes visuales de impacto**. La skill `impact-report` usa `gye mark_diagram` y `gye mark_screen` para representar mapas de impacto y cambios de pantalla en HTML/SVG. [Formato del informe de impacto (KO)](../impact-report-format.md)
- **Análisis estático ampliado en v0.9.5**. Abarca Lombok, lambdas y referencias a métodos de Java (`Class::method`), `NamingStrategy` personalizada, `cascade` y `orphanRemoval` de JPA, XML de MyBatis sin interfaz y `SqlSession`, `Facade` de Laravel (`getFacadeAccessor`), `@property` de clases base de Python e inyección de dependencias, y el grupo de BD compartida (`group`) entre fuentes. Las rutas incluyen literales de plantilla `.tsx`, `profiles.group` e `include` de Spring, `export namespace` de Express y `baseURL` por variables de entorno.
- **Sin adivinanzas y drift SHA-256 (`4b`):** nunca enlaza por parecido de nombre; lo no resuelto queda como `gap`. Si cambia el original, aísla y compara antes y ahora mediante detección de deriva estática sin llamar a ninguna IA.
- **Enlaces entre wikis (`gye link`):** apunta con `refers_to`/`same_as` mediante `kb.id` sin copiar texto privado; `C20_links` vigila `same`/`changed`/`gone`/`unchecked`. Funciona entre GitHub, GitLab y Git propio (`--as` resuelve nombres duplicados).
- **Conectores y privacidad:** integra Figma, Confluence y Jira. El programa no envía código fuera; solo las consultas hechas vía agente de IA siguen los términos de ese proveedor.
- **Clasificador opcional y automatización de palabras clave (Jev / `gye words --auto`, desactivado por defecto):** indexado, consultas, impacto, deriva y comprobaciones funcionan en local sin claves API. `use = "jev"` (`gye words --ask`) y la automatización de solo lectura (`auto_cli = "codex" | "agy"`, `gye words --auto`) solo admiten **wikis públicas (`public`)** por defecto; las privadas personales requieren `allow_private = true` o `allow_kbs` en `keyword-chooser.toml` protegido, y `deny_kbs` bloquea siempre primero ([clasificador Jev, KO][reference-선택형-키워드-분류기-jev]). Si Jev está habilitado, ejecuta `gye words --jev` antes de llamar al modelo. Con inspección TLS corporativa, configura `ca_file` y verifica la conexión con `gye doctor`.
- **Filtros por categoría/exclusión, estado en vivo y desinstalación limpia:** filtra `gye query`/`gye answer` con `--category`/`--only`, `--exclude-category` y `--exclude-source`; los hooks muestran el banner `SessionStart` y la duración de `gye`/`kb-*`; `gye self uninstall --dry-run` nunca borra wikis, registros ni datos de GitHub.

## Pilar 2 · Bucle de automejora que evita noches quemando tokens (`gye log`)

**En vez de quemar 100k+ tokens toda la noche en la dirección equivocada, leer las lecciones antes de editar sale mucho más barato y rápido.**

| Sin `gye log` | Con el bucle `gye log` |
|---|---|
| 1. Omite lecciones pasadas para «ahorrar tokens» | 1. Ejecuta primero `gye log lessons --files <rutas>` |
| 2. Vuelve a caer en la trampa de la semana pasada | 2. Inyecta **solo las lecciones de estos archivos, completas y literales** (la que ya está en un skill o una regla aparece como una línea con el archivo que hay que abrir) |
| 3. Una noche entera deshaciendo cambios erróneos | 3. Arranca en la dirección correcta desde el primer turno |

**Los hooks de recuperación automática de cuatro CLI** reinsertan las lecciones pertinentes en Claude Code, Codex, Antigravity y Gemini CLI. `SessionStart` las recupera tras compactar o limpiar el contexto, las nuevas peticiones se cotejan por palabras y `PreToolUse` o `BeforeTool` busca lecciones de los archivos antes de editarlos. Los hooks deducen el proyecto del clon actual y muestran hasta **50 lecciones y 24.000 caracteres** por consulta.

```sh
gye log learn "Webhook duplicado cobró dos veces" "Validar clave de idempotencia primero" \
  --project pay --when "editando webhooks de pago" --files src/pay/webhook.py
gye log lessons --files src/pay/webhook.py
gye log add done "[pay] Documentar reintentos de timeout"
gye log ask --when 7d
gye log share <id> --to @team-lessons
```

Registra correcciones y fallos repetidos automáticamente, impide la autoaprobación (revisión independiente o `confirm` humano), y avisa si el archivo cambió después. Las lecciones que el usuario escribió o confirmó no se anulan sin sus propias palabras (`--corrects` con `--said`). Ver [Registro de trabajo y lecciones (EN)](../guide/en/work-log.md).

## Comparativa con otras herramientas

| Criterio | Wikis manuales<br>(Notion · Confluence) | Wikis IA nube<br>(DeepWiki) | RAG vectorial<br>(BD embeddings) | Markdown local<br>(`CLAUDE.md` · Obsidian) | **Gungye Wiki**<br>(KAG estático + Git SQL) |
|---|---|---|---|---|---|
| **Ejecución y privacidad** | Nube | Subida externa | API + BD vectorial | Local | **100% local** (0 servidores, 0 API keys) |
| **Rastreo UI→API→BD** | Manual | Prosa IA | Fragmentos similares | Ninguno | **Multi-hop, `CRUD` y `NULL` estáticos** |
| **Citas y alucinaciones** | Manuales | Posibles conjeturas | Fragmentos cercanos | Solo prompt | **`archivo:línea` + `미확인`/`gap`** |
| **Frescura al día siguiente** | Obsoleta | Hasta reindexar | Mezcla viejo/nuevo | Manual | **SHA-256 sin IA lado a lado** |
| **Multirrepo + diseño/tickets** | Separados | Un repo | Solo código | Notas sueltas | **Multi-Git + Figma·Confluence·Jira** |
| **Lecciones / automejora** (memoria episódica y procedimental) | Manual | Ninguna | Ninguna | Crece sin control | **`gye log lessons`: cada coincidencia completa y el número de las no mostradas + alerta de deriva** |

**Cuándo encaja mejor:** equipos de ingeniería y agentes de IA que verifican código, reglas y decisiones cada día con pruebas exactas. Para portales narrativos no técnicos conviene Notion/Confluence; para explorar OSS público rápido, una wiki IA en la nube. Lenguajes no soportados y SQL dinámico quedan como `gap`/`unknown`.

## Guías por tarea

1. [Iniciar KB de equipo](../guide/en/start-a-team-kb.md) · 2. [Conectar repos y mapa](../guide/en/connect-repositories.md) · 3. [Rellenar huecos](../guide/en/fill-gaps.md) · 4. [Preguntar](../guide/en/ask.md) · 5. [Ponerse al día](../guide/en/update.md)
6. [Leer etiquetas](../guide/en/badges.md) · 7. [Importar otra KB](../guide/en/import-items.md) · 8. [Una wiki o varias](../guide/en/one-wiki-or-many.md)
9. [Registro y lecciones](../guide/en/work-log.md) · 10. [Seguridad por host Git](../guide/en/company-security.md) · 11. [Archivos grandes (git-annex, S3, NCP, Drive)](../guide/en/large-files.md) · 12. [Hooks, skills y guía de prompts (EN)](../guide/en/hooks-and-prompts.md)

<details>
<summary><b>Requisitos, servidores de lenguaje y alcance verificado</b></summary>

- Base: Git, uv, Python 3.11+. Servidores de lenguaje con `gye install <nombre> --yes`.
- Soportados: `typescript` (Node 20+), `java`/`spring` (Java 21+), `php` (PHP 8.2+, solo parser en Windows), `vue`, `angular`, `python`, `csharp` (.NET 10+), `luau` (Roblox / `luau-lsp` 1.71.0).
- Verificación: 251 enlaces de tabla (0 erróneos), 53/57 huecos resueltos (0 erróneos, 4 abiertos), 0/10 filas falsas confirmadas (muestra pequeña). Kotlin, Go y SQL dinámico aún pendientes.

</details>

<details>
<summary><b>Solución de problemas (código 4, certificados, Windows UTF-8)</b></summary>

- **Código `4`:** no se pudo comprobar el remoto y se detuvo por seguridad ([carpetas iniciales][reference-처음-여는-폴더와-받은-kb]).
- **`UnknownIssuer`:** usa `UV_SYSTEM_CERTS=1`, `--system-certificates` en `gye install parsers`, y `SSL_CERT_FILE` / `NODE_EXTRA_CA_CERTS`.
- **Windows PowerShell:** `[Console]::OutputEncoding = [Text.Encoding]::UTF8`.
- **Almacenamiento:** la fuente de verdad en Git son archivos `dumps/*.sql` (`sqldump-6`, cero columnas JSON); `kb.db` (SQLite) se reconstruye en local. Todo acceso pasa por el puerto hexagonal `StorePort`, permitiendo conectar adaptadores RDBMS externos sin tocar el dominio ni la aplicación. No sube el código fuente completo.

</details>

## Aviso y licencia

Se entrega tal cual ([SECURITY.md](../../SECURITY.md)). Licencia **[Elastic License 2.0](../../LICENSE)** (uso interno y modificación gratuitos; licencia de pago para ofrecerlo como servicio alojado y para Anthropic, PBC y filiales · [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)).

[reference-선택형-키워드-분류기-jev]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#선택형-키워드-분류기-jev
[reference-처음-여는-폴더와-받은-kb]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#처음-여는-폴더와-받은-kb
