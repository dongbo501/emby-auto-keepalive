<script setup lang="ts">
import { ref, computed, onMounted } from "vue";
import { Plus, Server as ServerIcon, ArrowLeft } from "lucide-vue-next";
import { api } from "../api";
import { action, date, polling } from "../ui";
import ClientFields from "./ClientFields.vue";
const props = defineProps<{ startNew: boolean }>(),
  emit = defineEmits(["opened"]);
const list = ref<any[]>([]),
  profiles = ref<any[]>([]),
  playbackSources = ref<any[]>([]),
  form = ref<any>(null),
  selected = ref<any>(null),
  sid = ref(""),
  libs = ref(""),
  itemId = ref(""),
  watched = ref<any>(null),
  busy = ref(false);
const profileOptions = computed(() => [
  ...profiles.value,
  ...playbackSources.value,
]);
const libraryOptions = computed(
  () => list.value.find((s) => s.id === sid.value)?.info?.libraries || [],
);
function setLibrary(id: string, checked: boolean) {
  const values = new Set(
    libs.value
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean),
  );
  if (checked) values.add(id);
  else values.delete(id);
  libs.value = [...values].join(", ");
}
const baseClient = () => ({
  client: "Emby Auto KeepAlive",
  version: "1.0",
  device: "KeepAlive",
  device_id: "",
  user_agent: "EmbyAutoKeepAlive/1.0",
  headers: {},
});
const defaults = () => ({
  name: "",
  url: "",
  username: "",
  password: "",
  token: "",
  user_id: "",
  authentication: "password",
  enabled: true,
  authorized: false,
  automatic: false,
  advance_cycle: true,
  cycle_days: 30,
  target_minutes: 60,
  target_max_minutes: null,
  early_days: 1,
  at: "03:00",
  jitter_minutes: 0,
  retries: 2,
  libraries: [],
  types: ["Movie", "Episode"],
  min_minutes: 1,
  randomize: true,
  quality: "auto",
  height: null,
  bitrate: null,
  watch_action: "preserve",
  notify: true,
  bark_group: "",
  bark_override: false,
  bark_url: "https://api.day.app",
  bark_key: "",
  notes: "",
  profile: "default",
  profile_source: "",
  client: baseClient(),
});
const bitrateMbps = computed<number | string>({
  get: () => form.value?.bitrate == null ? "" : form.value.bitrate / 1_000_000,
  set: (value) => {
    form.value.bitrate = value === "" ? null : Math.round(Number(value) * 1_000_000);
  },
});
async function load() {
  [list.value, profiles.value, playbackSources.value] = await Promise.all([
    api("servers"),
    api("profiles"),
    api("capture/playback-sources"),
  ]);
  if (selected.value)
    selected.value = list.value.find((x) => x.id === selected.value.id);
}
polling(load);
onMounted(async () => {
  if (props.startNew) {
    await load();
    edit();
    emit("opened");
  }
});
function applyProfile() {
  const f = form.value,
    p =
      f.profile === "default"
        ? profiles.value.find((p) => p.default)
        : profileOptions.value.find((p) => p.id === f.profile);
  f.client = p ? JSON.parse(JSON.stringify(p.client)) : baseClient();
  f.profile_source = p?.source || "";
}
function edit(s?: any) {
  sid.value = s?.id || "";
  form.value = s
    ? {
        ...defaults(),
        ...JSON.parse(JSON.stringify(s.form)),
        password: "",
        token: "",
      }
    : defaults();
  libs.value = form.value.libraries.join(", ");
  if (!s) applyProfile();
  selected.value = null;
}
async function save() {
  if (busy.value) return;
  busy.value = true;
  await action(async () => {
    const f = form.value;
    f.libraries = libs.value
      .split(/[,，]/)
      .map((x: string) => x.trim())
      .filter(Boolean);
    await api(
      "servers" + (sid.value ? "/" + sid.value : ""),
      sid.value ? "PUT" : "POST",
      { ...f, height: f.height || null, target_max_minutes: f.target_max_minutes || null },
    );
    form.value = null;
    await load();
  }, "服务器配置已保存");
  busy.value = false;
}
async function command(s: any, op: string) {
  await action(
    async () => {
      if (op === "delete" && !window.confirm("删除这台服务器及其任务记录？"))
        return;
      if (op === "toggle")
        await api("servers/" + s.id, "PUT", {
          ...s.form,
          enabled: !s.form.enabled,
        });
      else
        await api(
          "servers/" + s.id + (op === "delete" ? "" : "/" + op),
          op === "delete" ? "DELETE" : "POST",
        );
      await load();
      if (op === "check")
        selected.value = list.value.find((x) => x.id === s.id);
    },
    op === "run" ? "播放任务已入队" : "",
  );
}
function view(s: any) {
  selected.value = s;
  watched.value = null;
  itemId.value = "";
}
async function watchAction(op: string) {
  await action(async () => {
    if (op !== "preserve" && !confirm("确认修改此用户在该媒体上的观看状态？"))
      return;
    watched.value = await api(
      "servers/" +
        selected.value.id +
        "/watched/" +
        encodeURIComponent(itemId.value) +
        "?action=" +
        op,
      op === "preserve" ? "GET" : "POST",
    );
  });
}
</script>
<template>
  <div class="heading">
    <div>
      <h1>
        {{
          form
            ? sid
              ? "编辑服务器"
              : "新增服务器"
            : selected
              ? "服务器详情"
              : "Emby 服务器"
        }}
      </h1>
    </div>
    <button v-if="!form && !selected" class="primary" @click="edit()">
      <Plus :size="16" />添加服务器</button
    ><button
      v-else
      @click="
        form = null;
        selected = null;
      "
    >
      <ArrowLeft :size="16" />返回列表
    </button>
  </div>
  <form v-if="form" @submit.prevent="save" class="stack">
    <section class="panel">
      <h2>基本信息</h2>
      <div class="fields">
        <label
          >服务器名称<input
            v-model="form.name"
            required
            maxlength="100" /></label
        ><label
          >Emby API 地址<input
            v-model="form.url"
            type="url"
            required
            placeholder="https://media.example.com/emby" /></label
        ><label
          >认证方式<select v-model="form.authentication">
            <option value="password">用户名和密码</option>
            <option value="token">API Token</option>
          </select></label
        ><template v-if="form.authentication === 'password'"
          ><label>用户名<input v-model="form.username" required /></label
          ><label
            >密码<input
              v-model="form.password"
              type="password"
              autocomplete="new-password"
              :placeholder="sid ? '留空保留当前密码' : ''" /></label></template
        ><template v-else
          ><label>用户 ID<input v-model="form.user_id" required /></label
          ><label
            >Token<input
              v-model="form.token"
              type="password"
              autocomplete="off"
              :placeholder="
                sid ? '留空保留当前 Token' : ''
              " /></label></template
        ><label>备注<input v-model="form.notes" /></label>
      </div>
      <label class="check"
        ><input v-model="form.enabled" type="checkbox" />启用服务器</label
      ><label class="check"
        ><input
          v-model="form.authorized"
          type="checkbox"
        />我拥有管理权限或已获得此服务器的自动化播放许可</label
      >
    </section>
    <section class="panel">
      <h2>保号周期</h2>
      <div class="fields">
        <label
          >周期（天）<input
            v-model.number="form.cycle_days"
            type="number"
            min="1"
            required /></label
        ><label
          >目标观看时长（分钟）<input
            v-model.number="form.target_minutes"
            type="number"
            step="0.1"
            min="0.1"
            max="1440"
            required /></label
        ><label
          >随机时长上限（分钟，可选）<input
            v-model.number="form.target_max_minutes"
            type="number"
            step="0.1"
            :min="form.target_minutes || 0.1"
            max="1440"
            aria-describedby="duration-help"
            placeholder="留空使用固定时长" /></label
        ><label
          >提前执行（天）<input
            v-model.number="form.early_days"
            type="number"
            min="0"
            :max="form.cycle_days - 1"
            required /></label
        ><label>执行时间<input v-model="form.at" type="time" required /></label
        ><label
          >随机延迟上限（分钟）<input
            v-model.number="form.jitter_minutes"
            type="number"
            min="0"
            max="720" /></label
        ><label
          >失败重试次数<input
            v-model.number="form.retries"
            type="number"
            min="0"
            max="8"
        /></label>
      </div>
      <p id="duration-help">填写上限后，每个周期在目标时长和上限之间随机取值。留空使用固定时长。</p>
      <label class="check"
        ><input v-model="form.automatic" type="checkbox" />自动执行任务</label
      ><label class="check"
        ><input
          v-model="form.advance_cycle"
          type="checkbox"
        />成功后进入下一周期</label
      >
    </section>
    <section class="panel">
      <h2>播放设置</h2>
      <p id="server-quality-help">
        Direct Play 按原片码率和高度筛选，直接拉流，无需本机解码或服务端转码。码率和高度均可留空，表示不限制该项。
      </p>
      <div v-if="libraryOptions.length" class="actions">
        <label v-for="l in libraryOptions" :key="l.id" class="check"
          ><input
            type="checkbox"
            :checked="
              libs
                .split(',')
                .map((x) => x.trim())
                .includes(l.id)
            "
            @change="
              setLibrary(l.id, ($event.target as HTMLInputElement).checked)
            "
          />{{ l.name }}</label
        >
      </div>
      <div class="fields">
        <label
          >媒体库 ID（逗号分隔）<input
            v-model="libs"
            placeholder="留空使用全部可访问媒体库" /></label
        ><label
          >最短影片（分钟）<input
            v-model.number="form.min_minutes"
            type="number"
            min="0"
            step="0.1" /></label
        ><label
          >播放方式<select
            v-model="form.quality"
            aria-describedby="server-quality-help"
          >
            <option value="auto">自动协商</option>
            <option value="direct">Direct Play</option>
            <option value="remux">Direct Stream</option>
            <option value="transcode">Transcoding</option>
          </select></label
        ><label
          >最大码率（Mbps）<input
            v-model.number="bitrateMbps"
            type="number"
            min="0.000001"
            step="0.000001"
            aria-describedby="server-quality-help"
            placeholder="不限" /></label
        ><label
          >最大画面高度（px）<input
            v-model.number="form.height"
            type="number"
            min="1"
            aria-describedby="server-quality-help"
            placeholder="不限" /></label
        ><label
          >任务完成后<select v-model="form.watch_action">
            <option value="preserve">保留观看状态</option>
            <option value="unplayed">标记未观看并重置进度</option>
          </select></label
        >
      </div>
      <div class="actions">
        <label class="check"
          ><input
            v-model="form.types"
            type="checkbox"
            value="Movie"
          />电影</label
        ><label class="check"
          ><input
            v-model="form.types"
            type="checkbox"
            value="Episode"
          />电视剧</label
        ><label class="check"
          ><input v-model="form.randomize" type="checkbox" />随机选片</label
        >
      </div>
    </section>
    <section class="panel">
      <h2>客户端请求头配置</h2>
      <div class="fields">
        <label for="server-profile"
          >配置档<select
            id="server-profile"
            name="profile"
            v-model="form.profile"
            :aria-describedby="
              form.profile.startsWith('playback-')
                ? 'playback-header-help'
                : undefined
            "
            @change="applyProfile"
          >
            <option value="default">系统默认</option>
            <option value="project">本项目客户端配置</option>
            <option value="own">我的 App 配置</option>
            <option value="authorized">自定义授权配置</option>
            <option value="none">不添加额外请求头</option>
            <optgroup v-if="playbackSources.length" label="播放采集">
              <option v-for="p in playbackSources" :key="p.id" :value="p.id">
                {{ p.name }}
              </option>
            </optgroup>
            <optgroup v-if="profiles.length" label="已保存的配置档">
              <option v-for="p in profiles" :key="p.id" :value="p.id">
                {{ p.name }}
              </option>
            </optgroup>
            <option
              v-if="
                !['default', 'project', 'own', 'authorized', 'none'].includes(
                  form.profile,
                ) && !profileOptions.some((p) => p.id === form.profile)
              "
              :value="form.profile"
            >
              已保存的配置快照
            </option>
          </select></label
        ><label
          >配置来源<input
            v-model="form.profile_source"
            :required="['own', 'authorized'].includes(form.profile)"
            placeholder="本项目客户端"
        /></label>
      </div>
      <p v-if="form.profile.startsWith('playback-')" id="playback-header-help">
        采集来源提供 Accept 和 Accept-Language（如有）。客户端身份默认使用 Emby
        Auto KeepAlive。
      </p>
      <template v-if="form.profile !== 'none'"
        ><ClientFields v-model="form.client" />
        <details>
          <summary>预览非敏感配置</summary>
          <pre>{{ JSON.stringify(form.client, null, 2) }}</pre>
        </details></template
      ><button
        type="button"
        @click="
          form.profile = 'default';
          applyProfile();
        "
      >
        恢复系统默认
      </button>
    </section>
    <section class="panel">
      <h2>通知设置</h2>
      <label class="check"
        ><input v-model="form.notify" type="checkbox" />使用 Bark 通知</label
      ><label class="check"
        ><input
          v-model="form.bark_override"
          type="checkbox"
        />为此服务器单独配置 Bark</label
      >
      <div v-if="form.bark_override" class="fields">
        <label
          >专属 Bark 服务地址<input
            v-model="form.bark_url"
            type="url"
            required /></label
        ><label
          >专属 Device Key<input
            v-model="form.bark_key"
            type="password"
            autocomplete="off"
            placeholder="编辑时留空保留"
        /></label>
      </div>
      <label
        >服务器专属通知分组<input
          v-model="form.bark_group"
          placeholder="留空使用全局分组"
      /></label>
    </section>
    <div class="actions">
      <button type="submit" class="primary" :disabled="busy">保存服务器</button
      ><button type="button" @click="form = null">取消</button>
    </div>
  </form>
  <section v-else-if="selected" class="panel">
    <h2>{{ selected.form.name }}</h2>
    <p>{{ selected.form.url }}</p>
    <dl class="details">
      <template
        v-for="[k, v] in [
          ['连接状态', selected.health],
          ['周期状态', selected.cycle.status],
          ['上次完成', date(selected.completed)],
          ['本期开始', date(selected.anchor)],
          ['截止时间', date(selected.cycle.deadline)],
          ['下次执行', date(selected.cycle.next)],
          ['剩余天数', selected.cycle.days],
          ['本期目标（秒）', selected.cycle.target_seconds],
          [
            '有效 / 剩余秒数',
            Math.floor(selected.cycle.seconds) +
              ' / ' +
              Math.ceil(selected.cycle.remaining_seconds),
          ],
          ['服务器版本', selected.info.version],
          ['用户', selected.info.user],
          ['媒体数量', selected.info.count],
          ['连接错误', selected.info.error],
          ['备注', selected.form.notes],
        ]"
        :key="k"
        ><dt>{{ k }}</dt>
        <dd>{{ v ?? "—" }}</dd></template
      >
    </dl>
    <h3>可访问的媒体库</h3>
    <p v-for="l in selected.info.libraries" :key="l.id">
      {{ l.name }} · {{ l.id }}
    </p>
    <div class="actions">
      <button @click="command(selected, 'check')">检测连接</button
      ><button @click="edit(selected)">编辑配置</button>
    </div>
    <hr />
    <h3>观看状态</h3>
    <label>媒体 ID<input v-model="itemId" /></label>
    <div class="actions">
      <button :disabled="!itemId" @click="watchAction('preserve')">
        查看状态</button
      ><button :disabled="!itemId" @click="watchAction('reset')">
        重置进度</button
      ><button :disabled="!itemId" @click="watchAction('unplayed')">
        标记未观看
      </button>
    </div>
    <p v-if="watched">
      {{ watched.played ? "已观看" : "未观看" }} · {{ watched.position }} 秒
    </p>
  </section>
  <section v-else class="panel">
    <div v-if="!list.length" class="empty">
      <ServerIcon />
      <h3>尚未添加服务器</h3>
      <p>添加第一台 Emby 服务器，配置它的播放周期。</p>
    </div>
    <div v-else class="tablebox" tabindex="0" aria-label="服务器列表">
      <table>
        <thead>
          <tr>
            <th scope="col">服务器</th>
            <th scope="col">连接 / 周期</th>
            <th scope="col">截止日期</th>
            <th scope="col">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in list" :key="s.id">
            <th scope="row">
              <button class="textbtn" @click="view(s)">{{ s.form.name }}</button
              ><small>{{ s.form.url }}</small>
            </th>
            <td>
              {{ s.health }}<small>{{ s.cycle.status }}</small>
            </td>
            <td>{{ date(s.cycle.deadline, true) }}</td>
            <td>
              <div class="actions">
                <button @click="command(s, 'check')">检测</button
                ><button @click="command(s, 'run')">执行</button
                ><button @click="edit(s)">编辑</button
                ><button @click="command(s, 'toggle')">
                  {{ s.form.enabled ? "停用" : "启用" }}</button
                ><button @click="command(s, 'copy')">复制</button
                ><button @click="command(s, 'delete')">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
