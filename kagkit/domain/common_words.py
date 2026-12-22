"""Words that program code everywhere is made of: layers, frameworks, verbs, folders, file types.

A name or path of nothing but these says nothing about where it comes from. One word that is not
here is enough to make it a name of its own, so words of a trade stay out of the list. A longer
list refuses fewer harmless names and misses more private ones made of everyday words, such as
`net_asset_value`: measure both before adding many.
"""

from __future__ import annotations

import re

_WORDS = frozenset("""
abc about above abs abspath abstract abstractmethod accept access accordion account acquire action activate active
activerecord activity actix actual adapter add additional addr address admin adr aes after agent aggregate airflow akka
alamofire alembic alert alias alive all allow allowed alpine altsep amount an analyze ancestor and android angular animation
annotation ansible answer antd any api apis apollo app appdelegate append application apply arch architecture archive area arg
argparse args argument argv array article as ascii asgi aspnet assert assertion asset assign astro async at attach attempt
attr attribute attrs audit auth auth0 authentication author authorization authorize auto autofac autowired available avatar
average avg avro await aws axios axum azure babel back backend background backoff backup bad badge bar base base64 basename
basic batch batcher bazel be bean beat before begin benchmark between bin binary binascii bind binding bit bits black blade
block blocking blocksize blog bloom blue blueprint bo body book bookmark bool boolean boot bootstrap border bottle bottom
bound bounded box branch breadcrumb breadth break breaker bridge broken browser bubble buf buffer buffered buffering bufsize
bug build builder builtin builtins bulk bulma bundle bus business button by byte bytearray bytes cache cached caddy cakephp
calculate calendar call callable callback called can cancel capybara card cargo carousel cart case cassandra cast catch
category cause ceil celery center cert chain chakra change changed changelog changeset channel char character chart chat check
checkbox checked checkout child children chip chmod choice chr chromatic chunk chunker chunks ci circleci circuit city class
classes classmethod clean cleanup clear cli click client clock clone close closed cloud cls cluster cmd cmp cobra cocoa code
codec codeigniter col collection color column com combine command comment commit common comp compare compile compiler complete
completed complex component composables compose composer composite compress compressed compression compute concrete concurrent
condition conf config configuration configure confirm conflict conftest conn connect connection connector console const
constant constraint construct constructor consul consumer contact container contains content context contextlib contextmanager
contract contribute contributing control controller convert converter cookie copy core coredata cors cost count counter
country coverage cpp crates creat create created creation creator credential cron crud crypto cs csproj csrf css csv ctx
cucumber cur curdir currency current cursor custom customer customize cwd cypress d3 daemon dagger daily danger dao dapper
dark dart dashboard data database databricks datadog datagrid datasource date datetime day db dbcontext deadletter debounce
debug decimal decode decoder decorator dedent dedupe deepcopy def default define definition del delattr delay delegate
deletable delete deleted delitem delta demo dependabot dependencies dependency deploy deployment deprecated deprecation depth
deque desc descendant description deserialize design dest destroy detach detail dev develop developer development device
devise devnull dialog dict dictionary diesel diff digest digits dijkstra dir direct directive directory dirname disable
disabled discard dispatch dispatcher display dist divmod django do doc docker dockerfile doctrine document documentation
docusaurus does domain done dot double down download draft drag dramatiq drawer driver drizzle drop dropdown dropwizard dst
dto dummy dump dup duplicate duration dynamic dynamodb each echo ecto edit editable editor effect ejs elasticsearch election
electron elem element elixir eloquent email embed ember employee empty enable enabled enc encode encoded encoder encoding
encrypt end endpoint endswith engine ensure enter entity entries entry enum enumerate env environ environment envoy eof equal
erb err errno error esbuild escape eslint espresso eval evaluate event eviction ex example exc exceeded exception exchange
exclude exec executable execute execution executor exist exit expand expanduser expiration expire expired expiry explicit expo
export expose expr express expression exs ext extend extended extension external extra extract facade factory factorybot fail
failed failure fake faker fallback false family fastapi fastify favorite feature february feed feign fetch fiber fibonacci
field file filename fileno fileobj fill filter final find findall finder finish firebase firestore first firstlineno fix
fixture flag flask flatten flink float floor flow flush flutter flyway flyweight fmt fname fnmatch focus folder follower
following font footer for forbidden force forecast foreign forgot fork form format formatted formatter formik forward found
foundation frame framer framework from front frontend frozenset fs fsdecode fsencode fspath fstat full fullname func funcname
function functional functools future gateway gcp gemfile gemspec gen generate generated generator generic get getattr getcwd
getframe getitem getline getopt getpid getstate getter getvalue ghost gin git github gitignore gitlab glide global go gone
good google gorm gradle gradlew grafana grant graph graphql gray green grid group grpc grunt gson guard guest guide gulp
hadoop haml hanami handle handled handler hapi has hasattr hash have hbs hcl head header heading health healthy heap heapsort
heex height hello helm helmet help helper helpers hero heroku hex hibernate hidden hide high hikari hilt history hmac home
hono hook horizontal host hostname hour hourly hover how html http https husky hystrix icon id idempotency idempotent ident
identifier identity idle idx if ignore ignorecase image img immer impl implement implementation implemented import importlib
in inbox include included indent index indices inertia info information infra infrastructure inherit init initial initialize
inject injection inline inner input insert inside insomnia inspect inst install installation instance int integer integration
interactor interceptor interface internal interrupt interval into invalid invalidate invalidation invitation invite invoke
ionic ios ip is isabs isdigit isdir isfile isidentifier isinstance islink isspace issubclass issue istio it item iter iterable
iteration iterator itertools jackson jakarta january jar jasmine java javascript jenkins jenkinsfile jest jetpack jinja job
join joiner jooq jotai jpa jquery js json jsp jsx junit jupyter jwks jwt k8s kafka karma keep keras kernel key keyboard
keychain keycloak keyword keywords kind kit klass knex koa koin kotlin kotlinx kt ktor kts kubernetes kustomize kwargs kwds
label lambda lang language laravel large last latest launch layer layout lazy leader leaf leave left legacy len length lerna
less letter letters level levenshtein lib library license lifecycle light like limit limiter line linear linecache lineno link
lint linux liquibase list listdir listen listener literal livedata livewire load loader loading local locale localtime
location lock lodash log logback logger logging login logo logout logstash lombok long lookup loop low lower lru lstrip lua
machine machinery macro magic mail mailer mailers main maintenance make makedirs makefile manage management manager manifest
manual many map mapper mapping mariadb mark markdown marshmallow mask master match matcher material math maven max maximum
maxsize maybe md md5 media median member memcached memento memo memoized memory memoryview menu merge mergesort merkle message
messaging meta metadata method metric micro micronaut middle middleware migrate migration min minimum minio minute misc
missing mixpanel mjs mobile mobx mocha mock mockito mockk mockmvc mod modal mode model modified modify modname module moment
monday money mongo mongodb mongoose monitor monotonic month monthly morgan moshi mount mouse move mro msg mtime mui multer
multi multiple mutation mvc mvnw my mybatis mysql name named namedtuple namespace native nats nav navbar navigation nbytes neg
nest nestjs net netlify network new newline newrelic news newsletter next nextauth nginx ngrok ngrx no node non none normal
normalize normcase normpath not note notice notification notify now npm null num number numeric nunit nunjucks nuxt nuxtjs nx
oauth obj object observable observer octane of off offset ok okhttp old ollama on once one online only open openapi openid
openssl operation operator opt optimistic optimize option optional options opts or ord order ordered org organization orig
origin original orm os other out outbox outer output outside over overflow overlay override overview own owner pack package
pact pad page paginate pagination pair panel parallel param parameter pardir parent parse parser part partial partition pass
passport password pat patch path pathname pathsep pattern pause payment peewee pending per percent percentage percy
performance period permission persist persistence person pessimistic phoenix phone php pickle pid ping pinia pipe pipeline
pipfile pl placeholder plain platform play playbook player playwright plist plugin pnpm po podfile podman poetry point policy
poll pom pool pop popen popover popup port portal pos position posix posixpath post postal postcss postgres postman predicate
prefetch prefix preload prepare present presenter prettier prev preview previous price primary print priority prisma priv
private process processor prod produce producer product production profile prog program progress project projection prometheus
promise prompt prop properties property props protected proto protobuf protocol prototype provide provider proxy public
publish publisher pug pull pulsar puma pundit purge push put pwd py pydantic pyproject pyramid pytest python qualname quarkus
queries query queryset question queue quick quicksort quit quote rabbitmq rack radio radix rails raise rake random range
ransack rate ratio raw razor rb rdwr react reaction reactor read readable reader readinto readline readlines readme ready real
realm realpath receive recent recoil record recover recursive recv recycler red redact redirect redis redoc reduce reducer
redux ref refactor reference refresh region register registration registry reject relation relay release reload remainder
remix remote remove removed rename render renderer renovate repeat replace reply repo report repositories repository repr
request require required requirement res reset resilience4j resize resolve resolver resource response rest restart restore
result resume ret rethinkdb retrieve retrofit retry return reverse reversed review revoke rfind right role rollback rollbar
rollup root round route router routing row rpartition rpc rs rsa rspec rstrip rubocop rule run runner running runtime rxjava
rxjs rxswift safe saga sample sandbox sanitize sass save saved scala scale scan schedule scheduler schema scheme scope scrapy
screen script scroll scss sdk seaborn search second secondary section secure security seed seeder seeds seek seekable seen
select selection selector selenium self send sendall sender sentinel sentry sep separator seq sequelize sequence serde serial
serialize serializer serilog server service servlet session set setattr setdefault setitem setstate setter setting setup sh
sha1 sha256 shadcn share shared sheet shell shiro shopping short show shutdown shutil sibling side sidebar sidekiq sig sign
signal signalr signature signin signup simple simplefilter sinatra single singleton sinon site size skeleton skip sklearn
sleep slf4j slice slider slim sln slot small snapkit snapshot snowflake sock socket solr sort sorted source space spacy span
sparkpost spec special specification spinner split splitext splitlines splitter spring sql sqlalchemy sqlite sqlx src ssl
stack stage staging standard starlette start started starter startswith startup stat state stateful stateless statement static
staticmethod statistics stats status stderr stdin stdlib stdout step stepper stimulus stop storage store story storyboard
storybook str strapi strategy stream street strerror strict string strip stripe stripped struct structure struts stub style
sub subclass subject submit subprocess subscribe subscriber subscription subtree success suffix suffixes suite sum summary
sunday supabase super superset supertest support supported suppress svc svelte svg swagger swift swiftui switch swr symfony
sync synchronize syntax sys system tab table tableview tabs tag tail tailwind tanstack target task tauri team tell temp
tempfile template temporary tenant tensorflow term terminal terraform test testcontainers testing testng text textarea tf that
the theme then this thread threading thrift throttle throttled throw thumbnail thunk thymeleaf time timeout timer timestamp
title tls tmp to toast today todo toggle token tokenize tokio tomcat toml tomorrow too tool toolbar tooltip top topic
topological total tox trace traceback track tracker traefik trans transaction transform transformer translate translation tree
trigger trim trpc true truediv truncate try ts tsconfig tsx tuple turbo turbolinks tutorial twig txt typ type typed typeorm
typescript ui uid uikit unauthorized undo unicode unicorn union unique unit unix unknown unlink unlock unmask unpack
unsubscribe unsupported until unwrap unzip up update updated upgrade upload upper uri url urllib usage use usecase used user
username using utf utf8 util utilities utility uuid uvicorn vagrant val valibot valid validate validation validator valtio
value vapor var variable vault vb vendor verbose vercel verification verify version vertical vertx video view viewcontroller
viewer viewmodel viper virtual visible visit visitor vite vitest vo void vscode vue vuetify vuex wait walk warmup warn warning
warp watch watcher weak weakref weather web webapp webflux webhook webmvc webpack website week weekly weight welcome what when
whence where which while white whitespace widget width win window wiremock wishlist with without word wordpress work worker
workflow workmanager workspace world wrap wrapped wrapper writable write writer wsgi wwwroot xaml xcode xls xlsx xml xunit
yaml yarn year yearly yesterday yml your yup zap zero zip zipkin zod zone zookeeper zustand
""".split())

_NO_PLURAL = frozenset({"customs", "goods"})  # words of a trade that look like the plural of a common one
_ENDINGS = (("s", ""), ("es", ""), ("ies", "y"), ("d", ""), ("ed", ""), ("ing", ""), ("ing", "e"), ("r", ""), ("er", ""))
_PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[^\W_]")


def _is_common(word: str) -> bool:
    if len(word) == 1:
        return word.isascii()
    if word in _WORDS:
        return True
    if word in _NO_PLURAL:
        return False
    return any(word.endswith(end) and word.removesuffix(end) + instead in _WORDS for end, instead in _ENDINGS)


def only_common(text: str) -> bool:
    """Whether a name or path holds no word of its own: `getUserById` and `src/utils/date.py` do not."""
    return all(_is_common(part.lower()) for part in _PART.findall(text))
