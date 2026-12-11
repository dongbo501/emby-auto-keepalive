<script setup lang="ts">
import { ref, onMounted } from "vue";
import { api } from "../api";
import { action, date, size, zone, polling } from "../ui";
const settings = ref<any>(null),
  bark = ref<any>(null),
  system = ref<any>(null),
  history = ref<any[]>([]),
  tab = ref("Bark 通知");
const numeric = [
  ["concurrency", "并发任务上限", 1, 8],
  ["flush_seconds", "进度持久化间隔（秒）", 15, 600],
  ["heartbeat_seconds", "Emby 心跳间隔（秒）", 3, 60],
  ["stall_seconds", "媒体停滞超时（秒）", 10, 300],
  ["cache_kib", "SQLite 缓存（KiB）", 1024, 65536],
  ["wal_pages", "WAL 自动检查点（页）", 64, 4096],
  ["retention_days", "任务记录保留（天）", 7, 730],
] as const;
onMounted(() =>
  action(async () => {
    [settings.value, bark.value] = await Promise.all([
      api("settings"),
      api("bark"),
    ]);
  }),
);
polling(async () => {
  [system.value, history.value] = await Promise.all([
    api("system"),
    api("bark/history"),
  ]);
}, 5000);
async function saveBark() {
  await action(async () => {
    const { has_key, ...config } = bark.value;
    bark.value = await api("bark", "PUT", config);
  }, "Bark 配置已保存");
}
async function saveSystem() {
  await action(async () => {
    settings.value = await api("settings", "PUT", settings.value);
    zone.value = settings.value.timezone;
  }, "系统设置已保存");
}
</script>
<template>
  <div class="heading">
    <div><h1>系统设置</h1></div>
  </div>
  <div class="switcher">
    <button
      v-for="v in ['Bark 通知', '播放与存储', '系统状态']"
      :key="v"
      :aria-pressed="tab === v"
      @click="tab = v"
    >
      {{ v }}
    </button>
  </div>
  <template v-if="tab === 'Bark 通知' && bark"
    ><form class="panel" @submit.prevent="saveBark">
      <h2>Bark 通知</h2>
      <label class="check"
        ><input v-model="bark.enabled" type="checkbox" />启用推送</label
      >
      <div class="fields">
        <label>服务地址<input v-model="bark.url" type="url" required /></label
        ><label
          >Device Key<input
            v-model="bark.device_key"
            type="password"
            autocomplete="off"
            :placeholder="bark.has_key ? '已保存，留空保留' : ''" /></label
        ><label>分组<input v-model="bark.group" /></label
        ><label
          >超时（秒）<input
            v-model.number="bark.timeout"
            type="number"
            min="1"
            max="60" /></label
        ><label
          >最大重试次数<input
            v-model.number="bark.retries"
            type="number"
            min="0"
            max="8" /></label
        ><label
          >重试间隔（秒）<input
            v-model.number="bark.interval"
            type="number"
            min="1"
            max="1800"
        /></label>
      </div>
      <div class="actions">
        <label class="check"
          ><input v-model="bark.on_success" type="checkbox" />成功通知</label
        ><label class="check"
          ><input v-model="bark.on_failure" type="checkbox" />失败通知</label
        >
      </div>
      <div class="actions">
        <button class="primary">保存配置</button
        ><button
          type="button"
          @click="
            action(async () => {
              await api('bark/test', 'POST');
              history = await api('bark/history');
            }, '测试通知已入队')
          "
        >
          发送测试通知
        </button>
      </div>
    </form>
    <section class="panel">
      <h2>通知记录</h2>
      <p v-if="!history.length" class="muted">暂无通知记录</p>
      <div v-for="n in history" :key="n.id" class="row">
        <b>{{ n.title }}</b
        ><span>{{ n.state }} · {{ n.tries }} 次 {{ n.reason }}</span>
      </div>
    </section></template
  >
  <form
    v-if="tab === '播放与存储' && settings"
    class="panel"
    @submit.prevent="saveSystem"
  >
    <h2>播放与存储</h2>
    <div class="fields">
      <label>IANA 时区<input v-model="settings.timezone" required /></label
      ><label v-for="[key, label, min, max] in numeric" :key="key"
        >{{ label
        }}<input
          v-model.number="settings[key]"
          type="number"
          :min="min"
          :max="max"
          required /></label
      ><label
        >日志级别<select v-model="settings.log_level">
          <option>INFO</option>
          <option>WARNING</option>
          <option>ERROR</option>
        </select></label
      >
    </div>
    <button class="primary">保存设置</button>
  </form>
  <section v-if="tab === '系统状态' && system" class="panel">
    <h2>运行资源</h2>
    <dl class="details">
      <template
        v-for="[k, v] in [
          ['进程运行时间', Math.floor(system.uptime / 60) + ' 分钟'],
          ['进程及播放器内存', size(system.rss_bytes)],
          ['数据库', size(system.database_bytes)],
          ['WAL', size(system.wal_bytes)],
          ['事务提交（本次运行）', system.write_transactions],
          ['SQLite 日志模式', system.journal],
          [
            '内存采集记录',
            system.capture_count + ' / ' + system.capture_capacity,
          ],
        ]"
        :key="k"
        ><dt>{{ k }}</dt>
        <dd>{{ v }}</dd></template
      >
    </dl>
    <details v-if="system.io">
      <summary>容器块设备 I/O</summary>
      <pre>{{ system.io }}</pre>
    </details>
  </section>
</template>
