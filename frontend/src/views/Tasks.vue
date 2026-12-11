<script setup lang="ts">
import { ref } from "vue";
import { CalendarClock, RefreshCw } from "lucide-vue-next";
import { api } from "../api";
import { action, date, polling, taskNames } from "../ui";
const list = ref<any[]>([]),
  status = ref(""),
  offset = ref(0),
  expanded = ref(""),
  audit = ref<any[]>([]);
async function load() {
  [list.value, audit.value] = await Promise.all([
    api("tasks?limit=50&offset=" + offset.value + "&status=" + status.value),
    api("watch-log"),
  ]);
}
polling(load, 4000);
async function paging(n: number) {
  offset.value = Math.max(0, offset.value + n);
  await action(load);
}
async function clear() {
  if (confirm("清理已结束周期的本地任务记录？"))
    await action(async () => {
      await api("tasks/history", "DELETE");
      offset.value = 0;
      await load();
    }, "历史记录已清理");
}
</script>
<template>
  <div class="heading">
    <div><h1>自动任务</h1></div>
    <button @click="action(load)"><RefreshCw :size="16" />刷新</button>
  </div>
  <section class="panel">
    <div class="toolbar">
      <label
        >任务状态<select v-model="status" @change="paging(-offset)">
          <option value="">全部状态</option>
          <option v-for="(label, id) in taskNames" :key="id" :value="id">
            {{ label }}
          </option>
        </select></label
      ><button @click="clear">清理历史</button>
    </div>
    <div v-if="!list.length" class="empty">
      <CalendarClock />
      <h3>暂无任务记录</h3>
    </div>
    <div v-for="t in list" :key="t.id" class="taskline">
      <div class="row">
        <div>
          <b>{{ t.server_name }}</b
          ><small>{{ date(t.created) }} · {{ t.stage }}</small>
        </div>
        <span
          >{{ taskNames[t.status] }}
          <button @click="expanded = expanded === t.id ? '' : t.id">
            详情
          </button></span
        >
      </div>
      <progress
        :value="t.seconds"
        :max="t.target"
        aria-label="有效播放进度"
      ></progress
      ><small>{{ Math.floor(t.seconds) }} / {{ t.target }} 秒</small>
      <div v-if="expanded === t.id" class="inset">
        <p>
          执行次数 {{ t.attempts }} · 开始 {{ date(t.started) }} · 结束
          {{ date(t.finished) }}
        </p>
        <p v-if="t.status === 'retry'">下次重试 {{ date(t.wake) }}</p>
        <p v-if="t.error">{{ t.stage }} · {{ t.code }} · {{ t.error }}</p>
        <p v-if="t.watch_result">{{ t.watch_result }}</p>
        <p v-for="(m, i) in t.media" :key="i">
          {{ m.name }} · {{ m.session.PlayMethod }} ·
          {{ Math.floor(m.seconds) }} 秒
        </p>
        <button
          v-if="t.status === 'failed'"
          @click="
            action(async () => {
              await api('servers/' + t.server_id + '/run', 'POST');
              await load();
            }, '已加入队列')
          "
        >
          重新执行
        </button>
      </div>
    </div>
    <div class="actions">
      <button :disabled="offset === 0" @click="paging(-50)">上一页</button
      ><button :disabled="list.length < 50" @click="paging(50)">下一页</button>
    </div>
  </section>
  <section class="panel">
    <h2>观看状态修改记录</h2>
    <p v-if="!audit.length" class="muted">暂无手动修改记录</p>
    <div class="row" v-for="a in audit" :key="a.id">
      <span
        >{{ a.item }} ·
        {{ a.action === "reset" ? "重置进度" : "标记未观看" }}</span
      ><small>{{ date(a.at) }}</small>
    </div>
  </section>
</template>
