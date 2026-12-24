"""Words of programming and of nothing else: layers, frameworks, parts of a screen, verbs of code, file types.

A name or path of nothing but these says nothing about where it comes from. One word that is not here
is enough to make it a name of its own. A word that some trade uses too stays out, however common it is
in code: `value`, `order`, `rate`, `client`, `table`, `index`. With such words in the list a private
`net_asset_value` was missed. A harmless name that is refused can be reworded; a missed one cannot be
taken back.
"""

from __future__ import annotations

import re

_WORDS = frozenset("""
a an and at by for from has in into is not of on or the to with without
abstract adapter config configuration conftest const constructor controller decorator dto enum exception
getter handler helper hook impl init initializer instance interceptor interface iterator mapper middleware
module mutex namespace plugin polyfill prototype readme repository router runtime schema script serializer
service setter singleton stub subclass superclass tsconfig util utils validator view viewmodel wrapper
async await callback cache class debug default error func function http https json jwt lambda localhost logger
login logout metadata null oauth object param params parser password payload query regex request response
rpc server socket sql src stderr stdin stdout str string struct sync syntax test tests tls tmp
tuple txt typedef unicode url uri user username uuid websocket xml yaml yml
add append clone compile create delete deserialize dispatch encode decode fetch find get handle import
initialize invoke iterate merge mock override parse refactor remove render replace reset resolve serialize
set setup sort submit subscribe toggle update validate
android angular apache api app asp auth aws axios azure babel backend bootstrap celery cli cors crud css cypress
dart database db django docker dockerfile dom dotnet eloquent email eslint fastapi flask flutter frontend
github gitlab golang gradle graphql grpc gulp helm hibernate html ios java javascript jest jpa jquery js jsx junit
jvm kafka kotlin kubernetes laravel linux lodash main maven mongo mongodb mongoose mvc mysql nestjs nginx node npm
nuxt orm php postgres postgresql prisma pytest python rabbitmq rails react redis redux ruby sass scss selenium
sequelize spring sqlalchemy sqlite sqs svelte svg swagger swift symfony tailwind terraform tsx typescript vite vue vuex
webpack webapp www
autocomplete breadcrumb button checkbox clipboard component dialog dropdown footer layout modal navbar navigation
overlay page pagination placeholder popup scroll sidebar spinner textarea thumbnail toolbar tooltip viewport
widget
bin cmd dev dist docs env etc fixture lib migrations pkg spec static templates
py rb rs ts go kt cs cpp erb toml ini md
""".split())

_PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[^\W_]")


def _is_common(word: str) -> bool:
    if len(word) == 1:
        return word.isascii()
    return word in _WORDS or word.removesuffix("s") in _WORDS or word.removesuffix("ies") + "y" in _WORDS


def only_common(text: str) -> bool:
    """Whether a name or path holds no word of its own: `parseJsonRequest` and `src/utils/http.py` do not."""
    return all(_is_common(part.lower()) for part in _PART.findall(text))
