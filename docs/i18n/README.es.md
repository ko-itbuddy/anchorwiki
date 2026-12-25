<img src="../assets/banner.svg" alt="AnchorWiki: cada respuesta unida a su fuente" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | **Español** | [Deutsch](README.de.md)

«¿Qué tabla cambia cuando pulso este botón?» «¿Dónde se comprueba el plazo de reembolso?»

AnchorWiki reúne en un solo lugar el código de varios repositorios y los documentos de su equipo, y responde a preguntas como estas. Cada respuesta lleva el nombre de un archivo, un número de línea y un commit, para que pueda abrirlo y comprobarlo enseguida. Todo lo que no se ha verificado se marca como `미확인` (sin verificar).

- **Conecta la pantalla con la tabla.** Muestra a qué función de qué servidor llega una petición del código de pantalla, y qué tablas lee y escribe esa función, con la evidencia adjunta en cada paso.
- **Si no lo sabe, deja el hueco abierto.** No enlaza cosas porque sus nombres se parezcan. Los puntos que no pudo enlazar aparecen en una lista con el motivo.
- **Avisa cuando cambia el original.** La evidencia cuyo contenido ha cambiado se saca de la tabla, y el contenido del momento del registro y el actual se muestran aparte, uno al lado del otro.
- **Funciona en su ordenador.** No hay servidor que mantener, ni base de datos vectorial, ni clave API. El conocimiento se guarda en Git como archivos de texto SQL, así que el equipo lo comparte.
- **Qué sale al exterior:** el programa AnchorWiki no envía su código a ningún sitio. Sin embargo, si pregunta a través de un agente de IA o le pide que rellene huecos, lo que el agente lee (la pregunta, la evidencia, el código que abre) se envía a esa empresa de IA, bajo las condiciones de ese producto. La red se usa para `git fetch` en los repositorios fuente, para las descargas de uv y de `anc install`, y para las conexiones con Figma, Confluence y Jira. `answer.py`, `query.py`, `map.py` y `check.py` no usan IA.

Puede preguntar en lenguaje corriente en Claude Code, Codex CLI, Antigravity o Gemini CLI, o preguntar directamente con un comando. Si su equipo ya tiene una base de conocimiento y usted solo quiere preguntar, empiece por [Unirse a la base de conocimiento de un equipo](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base).

## Pruébelo en 5 minutos

Solo necesita [Git](https://git-scm.com/) y [uv](https://docs.astral.sh/uv/). Si no tiene Python 3.11, uv lo descarga.

```bash
git clone https://github.com/ko-itbuddy/anchorwiki.git
cd anchorwiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

La base de conocimiento de ejemplo está en coreano; la pregunta del último comando significa «¿Dónde se comprueba el plazo de reembolso?».

`install.py --verify` comprueba el entorno de ejecución, crea una wiki diminuta en una carpeta temporal, mira que la respuesta cite su fuente y la borra. Aparte del `.venv` que uv crea en esta carpeta, no instala nada, y no cambia la configuración de ningún agente.

Abre también tu agente de IA en esta carpeta `anchorwiki`. Así puedes preguntar enseguida. Para usarlo en otras carpetas, [instala el plugin](../reference.md#플러그인으로-설치하기) (en coreano).

`examples/shop` es una tienda en línea inventada. El último comando muestra una tabla y el texto original como los siguientes. También aparecen otras filas relacionadas; aquí solo se copian las dos primeras, con menos columnas.

| 신뢰도 | 위치 | 버전·커밋 해시 | 요약 |
|---|---|---|---|
| `[confirmed:model]` | `refund-policy.md#환불 정책 > 환불 가능 기간:1` | `sha:60920e4d2671` | 환불은 결제 후 7일 이내에만 요청할 수 있다. |
| `[confirmed:model]` | `refunds.py:12-14` | `git:e50ad5b5f4f6` | Allow refunds only within 7 days after payment. |

Los encabezados de las columnas significan confianza, ubicación, versión o hash de commit, y resumen. La primera fila apunta a la sección «plazo de reembolso» de la política de reembolsos, y su resumen dice que el reembolso solo se puede solicitar dentro de los 7 días posteriores al pago.

El documento que establece la regla y el código que la comprueba aparecieron juntos. `[confirmed:model]` significa que una IA lo revisó por separado y lo aprobó.

Para que una IA haga la instalación, pegue la frase siguiente tal como está.

```text
Clona https://github.com/ko-itbuddy/anchorwiki en la carpeta actual, ejecuta `uv run scripts/install.py --verify` y dime en español el resultado de la verificación.
```

## Guías por tarea

Las páginas de las guías están en inglés. Las páginas 1 a 5 van seguidas y usan como ejemplo una librería inventada. Si va a crear la base de conocimiento, sígalas en orden. Si solo va a preguntar, le bastan [Unirse a la base de conocimiento de un equipo](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base), [Hacer preguntas](../guide/en/ask.md) y [Leer las marcas de una respuesta](../guide/en/badges.md).

1. [Crear la base de conocimiento de un equipo](../guide/en/start-a-team-kb.md)
2. [Conectar repositorios y dibujar el mapa](../guide/en/connect-repositories.md)
3. [Rellenar los huecos](../guide/en/fill-gaps.md)
4. [Hacer preguntas](../guide/en/ask.md)
5. [Ponerse al día tras los cambios](../guide/en/update.md)
6. [Leer las marcas de una respuesta](../guide/en/badges.md)

## Qué necesita

| Lo que quiere hacer | Lo que necesita |
|---|---|
| Reunir documentos y código y preguntar sobre ellos | Git, uv, Python 3.11 o posterior |
| Dibujar el mapa | Lo anterior, más un programa de análisis (servidor de lenguaje) para cada lenguaje que use su código |
| Rellenar los huecos | Lo anterior, más un agente de IA como Claude Code |

Los servidores de lenguaje solo hacen falta para dibujar el mapa. `uv run scripts/anc.py install <nombre de instalación>` muestra primero el origen y el tamaño, y solo descarga cuando se añade `--yes`.

| Código que se va a leer | Nombre de instalación | Tamaño instalado | Lo que necesita antes |
|---|---|---|---|
| TypeScript·JavaScript | `typescript` | 26 MB | Node 20 o posterior |
| Java | `java` | 51 MB (tamaño de descarga) | Java 21 o posterior |
| Spring | `spring` y `java`, ambos | `spring` 88 MB (tamaño de descarga) | Java 21 o posterior |
| PHP·Laravel | `php` | 117 MB | Node. Este servidor (Intelephense) no es de código abierto. Consulte las condiciones de uso en el `LICENSE.txt` del paquete |
| Vue | `vue` | 48 MB | Node |
| Angular | `angular` | 53 MB | Node 22 en la versión 22.22.3 o posterior, 24 en la 24.15 o posterior, o 26 o posterior |
| Python | `python` | 19 MB | Node |

La parte de Java es la que más memoria usa. Dibujar por primera vez el mapa de dos ejemplos públicos (un servidor Spring y una pantalla Angular, 335 archivos de código) llevó 43,5 segundos y usó hasta unos 1,7 GB de memoria. Se midió una sola vez, en un Mac con 12 núcleos y 36 GB de memoria. Sin ningún cambio, volver a dibujarlo llevó 1,4 segundos, y una pregunta, alrededor de 1 segundo.

Una versión nueva se publica solo cuando las pruebas automáticas pasan en Windows, Linux y macOS. Los cambios intermedios pasan todas las pruebas en uno de estos sistemas. Todavía no se ha medido cuánto tarda en un repositorio grande de empresa.

## Hasta dónde se ha comprobado

| | Qué lee |
|---|---|
| **Comprobado con código público real** | Enlaces de las peticiones de pantalla (TypeScript, Angular) a servidores Spring y Laravel · rutas de API de servidores FastAPI, NestJS y Express · llamadas a funciones dentro de un repositorio (incluidas las plantillas Vue y los eventos de React) · tablas que leen y escriben Java (JDBC, JPA, Spring Data, MyBatis) y Laravel (Eloquent) · SQL dentro de código Python · definiciones de tablas de MySQL y PostgreSQL |
| **Probado solo con ejemplos inventados** | Tablas de Django, Flask-SQLAlchemy, SQLAlchemy, Prisma y TypeORM · SQL dentro de código TypeScript · peticiones HTTP de servidores Spring y Laravel a otros servidores · RabbitMQ, Kafka, Amazon SQS, colas de trabajos de Laravel · pantallas de aplicaciones React Native y lo que las abre (React Navigation, Expo Router) |

**Enlaces entre funciones y tablas:** se encontraron 251 en los ejemplos públicos. El agente de IA que desarrolla AnchorWiki los comparó con el código, y ninguno era erróneo. Los enlaces omitidos no se contaron.

**Huecos rellenados por IA:** se entregaron a una IA 57 huecos de siete ejemplos públicos. Respondió 53 y dejó 4 abiertos porque la evidencia no bastaba. Al comparar los 53 con respuestas fijadas de antemano, 0 eran erróneos. Sin embargo, 53 son demasiado pocos para concluir que no hay errores. Los 53 podrían ser correctos aunque la tasa de error real rondara el 5,5 %. El 5,5 % no es un valor medido. Los 57 no se eligieron al azar; se tomaron del principio de la lista de cada ejemplo. Son los mismos huecos con los que ya se probó una vez la versión anterior, entonces 60. Entre ambas pruebas se mejoraron las instrucciones para la IA, así que no es una prueba con huecos nuevos. Son 57 porque algunos huecos ya no aparecen en la lista de la nueva versión.

**Revisión que filtra las filas erróneas:** de 10 filas erróneas introducidas a propósito, ninguna quedó confirmada. La revisión por IA rechazó 9 y dejó una sin decidir porque la evidencia no bastaba. Esa es una dirección que coincide por igual con dos servidores, y solo una persona puede confirmarla. A la versión anterior se le escapó este caso (detectó 11 de 12). Diez es un número pequeño, así que esto no demuestra que ninguna fila errónea pueda pasar.

También hay cosas que todavía no puede leer. Hoy el mapa lee TypeScript, JavaScript, Vue, plantillas de Angular, Java, PHP y Python. Los archivos en otros lenguajes, como Kotlin, Go y C#, se cuentan como archivos no leídos. Tampoco puede leer todavía SQL ni direcciones construidos en tiempo de ejecución, ni herramientas de consulta como Knex, Sequelize y Drizzle. Por eso, que una respuesta no tenga evidencia no significa que la función no exista. Tenemos previsto ir añadiendo más lenguajes y herramientas poco a poco.

## Si se atasca

- **Código de salida `4`:** no se pudo comprobar un repositorio remoto. Se detuvo en lugar de responder con contenido antiguo. Compruebe si se puede acceder al repositorio que indica el mensaje y vuelva a ejecutarlo.
- **`check.py` falla con `empty input`:** es normal en una base de conocimiento nueva. Le está indicando qué elementos siguen vacíos.
- **Error `UnknownIssuer`:** su entorno tiene un programa de seguridad de la empresa que inspecciona el tráfico. Ponga `UV_SYSTEM_CERTS=1` delante del comando. En Windows PowerShell, ejecute primero `$env:UV_SYSTEM_CERTS = "1"`.
- **`map.py` se detiene diciendo que no hay servidor de lenguaje:** ejecute el `anc install ...` del mensaje como `uv run scripts/anc.py install ...`. [Dibujar el mapa](../guide/en/connect-repositories.md) explica cómo hacerlo.
- **`build.py` se detiene:** alguien editó `kb.db` directamente. Revise la copia que indica el mensaje. Si su contenido se puede desechar, ejecute `build.py --discard-db-changes`.

## Qué viene incluido y cómo conectar otra herramienta

Lee código, documentos, leyes y normas, artículos científicos y capturas de páginas web de repositorios Git. Incluye conectores que traen contenido de Figma, Confluence y Jira. Para saber cómo conectar otra herramienta, consulte [Configuración y especificaciones detalladas](../reference.md#다른-도구-연결하기) (en coreano).

## Más información

Estos documentos están en coreano.

- [Configuración y especificaciones detalladas](../reference.md): archivos y modelos de cada agente, ajustes de sincronización, estructura de las tablas, Figma·Confluence·Jira
- [Arquitectura](../architecture.md) · [Diagrama de arquitectura](../diagrams/kag-architecture.html) · [Diagrama de tablas](../reference.md#테이블-구조와-바꿔-쓰기) · [Convenciones para material externo](../conventions.md)
- [Registro de cambios](../../CHANGELOG.md) · [Guía para contribuir](../../CONTRIBUTING.md) · [Informar de problemas de seguridad](../../SECURITY.md)

Lo siguiente es un programa de escritorio (Rust) para ver el mapa de conocimiento, más conectores (Notion, Linear, GitLab) y más traducciones.

## Cómo es en el uso real

Este es el informe de una sesión de IA que dirige el trabajo en un proyecto privado (2026-12-25). Usa AnchorWiki desde el 22 de diciembre de 2026: primero una versión anterior y, desde el 24, la 0.8.0, todavía en desarrollo.

**Lo bueno**

- **No se olvidan las decisiones.** Cada vez que se resumía la conversación, la sesión solía olvidar lo decidido. Ahora pregunta al wiki antes de dar una orden. Se conservan 74 decisiones con la fecha, quién decidió y lo que dijo esa persona.
- **No se sigue por error una decisión antigua.** La decisión reemplazada queda marcada y lleva a la nueva.
- **La evidencia se abre al momento.** El texto de un repositorio viene con archivo, línea y commit; una decisión, con archivo y sección.
- **La búsqueda es rápida.** `anc ask` tardó 1,3 segundos en una pregunta. Incluye comprobar si las fuentes han cambiado, pero no el tiempo que una IA necesita para leer el resultado y escribir la respuesta.
- **Se pueden añadir herramientas propias.** La base de datos de búsqueda es un archivo SQLite, así que la sesión usa además un pequeño script de búsqueda que escribió ella misma y que lee el mismo wiki.

**Lo que cuesta trabajo**

- Si se pregunta con palabras que no están en el texto, puede no encontrar nada. Por eso se anotan en cada entrada las palabras que la gente podría usar.
- Solo se lee el texto confirmado con un commit. Después de cada decisión hay que reconstruir y comprobar el wiki.

## Por qué creé AnchorWiki

RAG solía traer fragmentos que parecían similares e inventar con ellos algo verosímil. CAG, que mete todo el material de una vez, costaba más cuanto más material había. Tampoco me gustaba que el conocimiento reunido con esfuerzo se guardara sin un formato definido.

Investigo este tema desde agosto de 2026. Mientras probaba distintos métodos, el resultado acabó pareciéndose a [KAG (generación aumentada con conocimiento)](https://github.com/openspg/kag). Por eso tomé las ventajas de KAG y las añadí a las funciones actuales de la wiki. La construyo reuniendo lo que ha resultado bueno en el uso real.

El conocimiento solo se guarda si cumple un formato definido, y cada respuesta indica de dónde viene. Lo que no está comprobado se marca como "미확인" (sin verificar).

El trabajo lo hacen primero las herramientas de análisis estático. Con los hashes de Git, entre otros medios, distinguen lo que cambió y buscan lo necesario; la IA lee ese resultado y lo explica.

De aquí en adelante tengo previsto mejorar el rendimiento y seguir reduciendo el consumo de tokens y las alucinaciones (respuestas falsas que la IA se inventa).

En qué se diferencia de RAG y CAG se explica en el [documento comparativo](../rag-vs-cag-vs-kag.md). Su nombre anterior es KAG Wiki Harness.

## Descargo de responsabilidad

AnchorWiki se ofrece tal cual. Los archivos que van a git no guardan el texto de los documentos ni del código que registras, pero sí resúmenes (que pueden ser la primera frase del original), nombres, comentarios de tablas y columnas y direcciones de servidores. El texto está en la base de datos de cada ordenador ([qué se guarda, en inglés](../guide/en/start-a-team-kb.md#2-know-what-goes-into-the-repository)). Se omiten los fragmentos con un valor reconocido como contraseña o clave, pero no se reconocen todos, y no se filtran nombres, datos de contacto ni otra información confidencial. Quien usa AnchorWiki decide qué se guarda y quién lo ve, y responde de ello. La comprobación que detiene un push a un repositorio público reduce los errores, pero no garantiza que no haya filtraciones.

En la medida en que la ley lo permita, el autor no responde de los daños derivados del uso de AnchorWiki, incluida la filtración de información confidencial. Las condiciones exactas están en "No Liability", en el archivo [LICENSE](../../LICENSE).

## Licencia

- Licencia de este repositorio: **[Elastic License 2.0](../../LICENSE)**. Puede usarlo, modificarlo y distribuirlo gratis, también en el trabajo y en empresas. El código fuente está disponible, pero no es una licencia de código abierto. Los términos exactos son los del archivo `LICENSE`.
  - **No como servicio en la nube:** para ofrecer AnchorWiki a otros como servicio alojado o gestionado se necesita una licencia de pago. Pregunte a [ko-itbuddy](https://github.com/ko-itbuddy) en GitHub.
  - **Al distribuirlo:** entregue también la licencia y conserve los avisos de copyright y de licencia. Si modificó AnchorWiki, indíquelo.
  - **Anthropic, PBC y sus afiliados:** necesitan una licencia de pago.
- Licencias de las herramientas que se usan con él: [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
