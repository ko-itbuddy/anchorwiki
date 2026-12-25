"""An invented studio that sells classes, and twenty questions about where its code is (issue 111).

Written before the first measuring, and not changed after it: the words people read on the screens,
in Korean and in English, and everyday words for the same things.

A question leads to the right code when one of its files is among the first three files of this
repository that the printed answer of `answer.py` names. It is asked right after the repository was
added and read, with no step of an AI.
"""

from __future__ import annotations

_WEB_API = """const send = (method, url, body) => fetch(url, { method, body: JSON.stringify(body) });

export const createBooking = (classId) => send("POST", "/api/bookings", { classId });
export const cancelBooking = (id) => fetch(`/api/bookings/${id}`, { method: "DELETE" });
export const joinWaitlist = (classId) => fetch("/api/waitlist", { method: "POST", body: classId });
export const changePassword = (next) => fetch("/api/me/password", { method: "PUT", body: next });
export const closeAccount = () => fetch("/api/me", { method: "DELETE" });
export const addCard = (card) => fetch("/api/cards", { method: "POST", body: card });
"""

_CLASS_LIST = """import { createBooking, joinWaitlist } from "../api";

export function ClassList({ classes }) {
  return (<main>
    <h1>수업 시간표</h1>
    <table>
      <thead><tr><th>수업</th><th>남은 자리</th></tr></thead>
      <tbody>{classes.map((one) => (<tr key={one.id}>
        <td>{one.name}</td>
        <td>{one.left}</td>
        <td><button onClick={() => createBooking(one.id)}>예약하기</button></td>
        <td><button onClick={() => joinWaitlist(one.id)}>대기 등록</button></td>
      </tr>))}</tbody>
    </table>
  </main>);
}
"""

_MY_BOOKINGS = """import { cancelBooking } from "../api";

export function MyBookings({ bookings }) {
  return (<main>
    <h1>내 예약</h1>
    <ul>{bookings.map((one) => (<li key={one.id}>
      {one.name} <button onClick={() => cancelBooking(one.id)}>예약 취소</button>
    </li>))}</ul>
  </main>);
}
"""

_ACCOUNT = """import { changePassword, closeAccount } from "../api";

export function Account({ password, setPassword, phone, setPhone }) {
  const submit = (event) => { event.preventDefault(); changePassword(password); };
  return (<main>
    <h1>Account settings</h1>
    <label>휴대폰 번호 <input value={phone} onChange={(e) => setPhone(e.target.value)} /></label>
    <form onSubmit={submit}>
      <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
      <button type="submit">Change password</button>
    </form>
    <button onClick={closeAccount}>Delete account</button>
  </main>);
}
"""

_PAYMENT = """import { addCard } from "../api";

export function Payment({ card }) {
  return (<section>
    <h2>결제 수단</h2>
    <button onClick={() => addCard(card)}>카드 등록</button>
  </section>);
}
"""

_ADMIN_API = """export const suspendMember = (id) => fetch(`/api/members/${id}/suspend`, { method: "POST" });
export const exportMembers = () => fetch("/api/members/export");
export const approveRefund = (id) => fetch(`/api/refunds/${id}/approve`, { method: "POST" });
export const rejectRefund = (id) => fetch(`/api/refunds/${id}/reject`, { method: "POST" });
export const createClass = (name) => fetch("/api/classes", { method: "POST", body: name });
export const inviteCoach = (email) => fetch("/api/coaches/invite", { method: "POST", body: email });
export const publishNotice = (body) => fetch("/api/notices", { method: "POST", body });
"""

_MEMBERS = """<template>
  <h1>회원 관리</h1>
  <button @click="download">Export list</button>
  <ul>
    <li v-for="member in members" :key="member.id">
      {{ member.name }}
      <button @click="stop(member.id)">이용 정지</button>
    </li>
  </ul>
</template>

<script>
import { suspendMember, exportMembers } from "../api";

export default {
  props: ["members"],
  methods: {
    stop(id) { suspendMember(id); },
    download() { exportMembers(); },
  },
};
</script>
"""

_REFUNDS = """<template>
  <h1>환불 요청</h1>
  <div v-for="one in refunds" :key="one.id">
    <span>{{ one.member }}</span>
    <button @click="approve(one.id)">승인</button>
    <button @click="reject(one.id)">Reject</button>
  </div>
</template>

<script setup>
import { approveRefund, rejectRefund } from "../api";

defineProps(["refunds"]);
const approve = (id) => approveRefund(id);
const reject = (id) => rejectRefund(id);
</script>
"""

_NEW_CLASS = """<template>
  <h2>New class</h2>
  <form @submit.prevent="save">
    <input v-model="name" />
    <button type="submit">Create class</button>
  </form>
</template>

<script setup>
import { ref } from "vue";
import { createClass } from "../api";

const name = ref("");
function save() { createClass(name.value); }
</script>
"""

_COACHES = """<template>
  <el-input v-model="email" />
  <el-button type="primary" @click="invite">강사 초대</el-button>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { inviteCoach } from "../api";

const email = ref("");
const invite = () => inviteCoach(email.value);
</script>
"""

_NOTICES = """<template>
  <textarea v-model="body"></textarea>
  <button @click="send">{{ $t('notice.send') }}</button>
</template>

<script setup>
import { ref } from "vue";
import { publishNotice } from "../api";

const body = ref("");
const send = () => publishNotice(body.value);
</script>
"""


def _router(*routes: tuple[str, str, str]) -> str:
    """An Express router with one function for each (method, path, name)."""
    said = ['const express = require("express");', "const router = express.Router();", ""]
    for method, path, name in routes:
        said += [f"function {name}(req, res) {{ res.sendStatus(204); }}", f'router.{method}("{path}", {name});']
    return "\n".join([*said, "", "module.exports = router;", ""])


_SERVER = """const express = require("express");
const app = express();
app.use("/api", require("./bookings"));
app.use("/api", require("./account"));
app.use("/api", require("./cards"));
app.use("/api", require("./members"));
app.use("/api", require("./refunds"));
app.use("/api", require("./classes"));
app.use("/api", require("./coaches"));
app.use("/api", require("./notices"));
app.listen(3000);
"""

FILES = {
    "web/src/api.js": _WEB_API,
    "web/src/screens/ClassList.jsx": _CLASS_LIST,
    "web/src/screens/MyBookings.jsx": _MY_BOOKINGS,
    "web/src/screens/Account.jsx": _ACCOUNT,
    "web/src/screens/Payment.jsx": _PAYMENT,
    "admin/src/api.js": _ADMIN_API,
    "admin/src/views/Members.vue": _MEMBERS,
    "admin/src/views/Refunds.vue": _REFUNDS,
    "admin/src/views/NewClass.vue": _NEW_CLASS,
    "admin/src/views/Coaches.vue": _COACHES,
    "admin/src/views/Notices.vue": _NOTICES,
    "admin/src/locales/ko.json": '{ "notice": { "send": "공지 보내기" } }\n',
    "server/app.js": _SERVER,
    "server/bookings.js": _router(("post", "/bookings", "createBooking"), ("delete", "/bookings/:id", "cancelBooking"),
                                  ("post", "/waitlist", "joinWaitlist")),
    "server/account.js": _router(("put", "/me/password", "changePassword"), ("delete", "/me", "closeAccount")),
    "server/cards.js": _router(("post", "/cards", "addCard")),
    "server/members.js": _router(("post", "/members/:id/suspend", "suspendMember"), ("get", "/members/export", "exportMembers")),
    "server/refunds.js": _router(("post", "/refunds/:id/approve", "approveRefund"), ("post", "/refunds/:id/reject", "rejectRefund")),
    "server/classes.js": _router(("post", "/classes", "createClass")),
    "server/coaches.js": _router(("post", "/coaches/invite", "inviteCoach")),
    "server/notices.js": _router(("post", "/notices", "publishNotice")),
}

_BOOKING = ("web/src/screens/ClassList.jsx", "server/bookings.js")
_CANCEL = ("web/src/screens/MyBookings.jsx", "server/bookings.js")
_ACCOUNT_AT = ("web/src/screens/Account.jsx", "server/account.js")
_CARD = ("web/src/screens/Payment.jsx", "server/cards.js")
_MEMBER = ("admin/src/views/Members.vue", "server/members.js")
_REFUND = ("admin/src/views/Refunds.vue", "server/refunds.js")
_CLASS = ("admin/src/views/NewClass.vue", "server/classes.js")
_COACH = ("admin/src/views/Coaches.vue", "server/coaches.js")
_NOTICE = ("admin/src/views/Notices.vue", "server/notices.js")

# (question, the files of which one has to be among the first three)
QUESTIONS = (
    ("예약하기 버튼은 어디서 처리해?", _BOOKING),
    ("예약 취소는 어느 코드야?", _CANCEL),
    ("카드 등록 화면", _CARD),
    ("회원 관리", _MEMBER),
    ("환불 요청 화면 어디 있어?", _REFUND),
    ("이용 정지", _MEMBER),
    ("강사 초대", _COACH),
    ("공지 보내기", _NOTICE),
    ("Change password", _ACCOUNT_AT),
    ("Delete account", _ACCOUNT_AT),
    ("Export list", _MEMBER),
    ("Reject button", _REFUND),
    ("Create class", _CLASS),
    ("휴대폰 번호 입력하는 곳", _ACCOUNT_AT),
    ("비밀번호 바꾸는 데가 어디야?", _ACCOUNT_AT),
    ("탈퇴는 어디서 해?", _ACCOUNT_AT),
    ("돈 돌려주는 건 어디서 처리해?", _REFUND),
    ("선생님 새로 부르는 기능", _COACH),
    ("수업이 꽉 찼을 때 줄 서는 거", ("web/src/screens/ClassList.jsx", "server/bookings.js")),
    ("where do we ban a member?", _MEMBER),
)
