<script setup lang="ts">
import { ref, computed, onMounted } from "vue";
import { ElSwitch } from "element-plus";
import "element-plus/es/components/switch/style/css";
import { ScanLine, Download } from "lucide-vue-next";
import { api } from "../api";
import { action, copyText, date, download, polling } from "../ui";
const emit = defineEmits(["profile"]);
const list = ref<any[]>([]),
  selected = ref<any>(null),
  compare = ref<any>(null),
  q = ref(""),
  path = ref(""),
  since = ref(""),
  until = ref(""),
  total = ref(0),
  offset = ref(0),
  live = ref(true),
  cfg = ref<any>(null),
  configure = ref(false),
  nets = ref(""),
  body = ref("");
function params() {
  return new URLSearchParams({
    q: q.value,
    path: path.value,
    since: String(since.value ? new Date(since.value).getTime() / 1000 : 0),
    until: String(until.value ? new Date(until.value).getTime() / 1000 : 0),
  }).toString();
}
async function load() {
  const data = await api(
    "capture?" + params() + "&limit=50&offset=" + offset.value,
  );
  list.value = data.items;
  total.value = data.total;
}
async function search(delta = 0) {
  offset.value = Math.max(0, delta);
  await action(load);
}
polling(async () => {
  if (live.value) await load();
}, 2500);
onMounted(() =>
  action(async () => {
    cfg.value = await api("capture/config");
    nets.value = cfg.value.networks.join(", ");
    body.value = JSON.stringify(cfg.value.response, null, 2);
  }),
);
const demo = ref<any>(null);
async function demoAction(operation = "") {
  await action(async () => {
    demo.value = await api(
      "capture/demo" + (operation ? "/" + operation : ""),
      operation ? "POST" : "GET",
    );
  });
}
const diff = computed(() => {
  if (!selected.value || !compare.value) return [];
  const a = selected.value.headers,
    b = compare.value.headers;
  return [...new Set([...Object.keys(a), ...Object.keys(b)])]
    .filter((k) => a[k] !== b[k])
    .map((k) => [k, a[k] ?? "—", b[k] ?? "—"]);
});
function clear() {
  if (confirm("清空当前所有内存采集记录？"))
    action(async () => {
      await api("capture", "DELETE");
      selected.value = null;
      compare.value = null;
      await search();
    });
}
function save() {
  action(async () => {
    cfg.value.networks = nets.value
      .split(",")
      .map((x: string) => x.trim())
      .filter(Boolean);
    cfg.value.response = JSON.parse(body.value);
    cfg.value = await api("capture/config", "PUT", cfg.value);
    configure.value = false;
  }, "采集设置已保存");
}
</script>
<template>
  <div class="heading">
    <div>
      <p class="eyebrow">API INSPECTOR</p>
      <h1>请求头采集</h1>
    </div>
    <div class="actions">
      <button @click="demo ? (demo = null) : demoAction()">演示播放</button>
      <button @click="configure = !configure">
        {{ configure ? "收起配置" : "监听设置" }}
      </button>
    </div>
  </div>
  <section v-if="demo" class="panel">
    <h2>App 登录与播放采集</h2>
    <template v-if="demo.active"
      ><p>
        在 App 中连接当前采集地址，登录后打开「演示媒体库」中的「{{
          demo.title
        }}」。
      </p>
      <dl class="details">
        <dt>用户名</dt>
        <dd>{{ demo.username }}</dd>
        <dt>演示密码</dt>
        <dd>
          <code>{{ demo.password }}</code>
        </dd>
      </dl>
      <button @click="demoAction('stop')">结束演示</button></template
    >
    <template v-else
      ><p>开启后会生成专用测试账号，提供一段 30 秒的 H.264 / AAC 视频。</p>
      <button class="primary" @click="demoAction('start')">
        开启演示
      </button></template
    >
  </section>
  <form v-if="configure && cfg" class="panel" @submit.prevent="save">
    <h2>监听设置</h2>
    <div class="fields">
      <label>可信来源（CIDR，逗号分隔）<input v-model="nets" required /></label
      ><label
        >缓存容量<input
          v-model.number="cfg.capacity"
          type="number"
          min="1"
          max="2000" /></label
      ><label
        >响应状态码<input
          v-model.number="cfg.status"
          type="number"
          min="200"
          max="599" /></label
      ><label>响应 JSON<textarea v-model="body" rows="3" /></label>
    </div>
    <label class="check"
      ><input v-model="cfg.enabled" type="checkbox" />启用采集</label
    ><button class="primary">保存设置</button>
  </form>
  <section class="panel">
    <form @submit.prevent="search()" class="filter">
      <label>客户端 / 版本 / UA<input v-model="q" type="search" /></label
      ><label>路径包含<input v-model="path" type="search" /></label
      ><label
        >从（浏览器本地时间）<input
          v-model="since"
          type="datetime-local" /></label
      ><label>到<input v-model="until" type="datetime-local" /></label
      ><button>筛选</button>
    </form>
    <div class="toolbar">
      <span class="actions"
        ><ElSwitch
          v-model="live"
          aria-label="实时更新"
          style="--el-switch-on-color: #195a46"
        />实时更新 · {{ total }} 条</span
      >
      <div class="actions">
        <button
          @click="
            action(async () =>
              download(
                'capture',
                (await api('capture?' + params() + '&limit=2000')).items,
              ),
            )
          "
        >
          <Download :size="15" />导出 JSON</button
        ><button @click="clear">清空</button>
      </div>
    </div>
    <div v-if="!list.length" class="empty">
      <ScanLine />
      <h3>等待测试请求</h3>
      <p>向可信网络内的采集地址发送请求，默认端口为 18096。</p>
    </div>
    <div v-else class="tablebox" tabindex="0" aria-label="采集记录">
      <table>
        <thead>
          <tr>
            <th scope="col">时间 / 来源</th>
            <th scope="col">请求</th>
            <th scope="col">客户端</th>
            <th scope="col">状态</th>
            <th scope="col">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in list" :key="r.id">
            <td>
              {{ date(r.at, true) }}<small>{{ r.source }}</small>
            </td>
            <th scope="row">{{ r.method }} {{ r.path }}</th>
            <td>{{ r.client.client || r.headers["user-agent"] || "—" }}</td>
            <td>{{ r.status }}</td>
            <td>
              <div class="actions">
                <button
                  @click="
                    selected = r;
                    compare = null;
                  "
                >
                  检查</button
                ><button
                  :disabled="!selected || selected.id === r.id"
                  @click="compare = r"
                >
                  对比
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="total > 50 || offset" class="actions">
      <button :disabled="!offset" @click="search(offset - 50)">上一页</button
      ><button :disabled="offset + 50 >= total" @click="search(offset + 50)">
        下一页
      </button>
    </div>
  </section>
  <section v-if="selected" class="panel">
    <div class="panel-title">
      <h2>{{ selected.method }} {{ selected.path }}</h2>
      <button
        @click="
          selected = null;
          compare = null;
        "
      >
        关闭
      </button>
    </div>
    <small
      >{{ selected.duration_ms }} ms · Query 参数名
      {{ selected.query_names.join(", ") || "—" }}</small
    >
    <pre>{{ JSON.stringify(selected.headers, null, 2) }}</pre>
    <div class="actions">
      <button
        @click="
          action(() => copyText(JSON.stringify(selected, null, 2)), '已复制')
        "
      >
        复制 JSON</button
      ><button
        @click="
          action(async () =>
            emit('profile', await api('profiles/capture/' + selected.id)),
          )
        "
      >
        保存为配置档
      </button>
    </div>
    <template v-if="compare"
      ><h3>字段差异 · {{ compare.method }} {{ compare.path }}</h3>
      <p v-if="!diff.length">两个请求的请求头相同</p>
      <div v-for="[key, left, right] in diff" :key="key" class="inset">
        <b>{{ key }}</b>
        <pre>{{ left }} → {{ right }}</pre>
      </div></template
    >
  </section>
</template>
