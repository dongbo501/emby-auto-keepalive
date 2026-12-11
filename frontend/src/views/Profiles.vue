<script setup lang="ts">
import { ref, onMounted, nextTick } from "vue";
import { Files, Plus } from "lucide-vue-next";
import ClientFields from "./ClientFields.vue";
import { api } from "../api";
import { action, date, download, report } from "../ui";
const props = defineProps<{ captureId: string }>(),
  emit = defineEmits(["close-capture"]);
const list = ref<any[]>([]),
  form = ref<any>(null),
  pid = ref(""),
  file = ref<HTMLInputElement>(),
  nameInput = ref<HTMLInputElement>(),
  captureError = ref(""),
  saving = ref(false);
async function load() {
  list.value = await api("profiles");
}
function edit(p?: any) {
  pid.value = p?.id || "";
  form.value = p
    ? JSON.parse(JSON.stringify(p))
    : {
        name: "",
        kind: "own",
        source: "",
        scope: "",
        authorized: false,
        client: {
          client: "",
          version: "1.0",
          device: "KeepAlive",
          device_id: "",
          user_agent: "EmbyAutoKeepAlive/1.0",
          headers: {},
        },
      };
  for (const k of ["id", "created", "updated", "default"]) delete form.value[k];
}
async function openCapture() {
  captureError.value = "";
  try {
    const draft = await api("profiles/capture/" + props.captureId);
    edit();
    Object.assign(form.value, draft);
    await nextTick();
    nameInput.value?.focus();
  } catch (e) {
    captureError.value = e instanceof Error ? e.message : "读取采集记录失败";
  }
}
onMounted(() => props.captureId ? openCapture() : load().catch(report));
function close() {
  if (props.captureId) emit("close-capture");
  else form.value = null;
}
async function save() {
  if (saving.value) return;
  saving.value = true;
  try {
    await action(async () => {
      await api(
        "profiles" + (pid.value ? "/" + pid.value : ""),
        pid.value ? "PUT" : "POST",
        form.value,
      );
      close();
      if (!props.captureId) await load();
    }, "配置档已保存");
  } finally {
    saving.value = false;
  }
}
async function op(p: any, cmd: string) {
  await action(async () => {
    if (cmd === "export") {
      download(p.name, await api("profiles/" + p.id + "/export"));
      return;
    }
    if (cmd === "delete" && !confirm("删除配置档？已保存的服务器快照会保留。"))
      return;
    await api(
      "profiles/" + p.id + (cmd === "delete" ? "" : "/" + cmd),
      cmd === "delete" ? "DELETE" : "POST",
    );
    await load();
  });
}
async function importFile(e: Event) {
  const input = e.target as HTMLInputElement;
  const f = input.files?.[0];
  if (!f) return;
  await action(async () => {
    if (f.size > 65536) throw Error("文件超过 64 KB");
    const data = JSON.parse(await f.text());
    data.authorized = false;
    edit();
    Object.assign(form.value, data);
  });
  input.value = "";
}
</script>
<template>
  <div class="heading">
    <div>
      <h1>{{ form || captureId ? (pid ? "编辑配置档" : "新增配置档") : "请求头配置档" }}</h1>
    </div>
    <div v-if="!form && !captureId" class="actions">
      <input
        hidden
        ref="file"
        type="file"
        accept=".json,application/json"
        @change="importFile"
      /><button @click="file?.click()">导入 JSON</button
      ><button class="primary" @click="edit()">
        <Plus :size="16" />新增配置档
      </button>
    </div>
    <button v-else type="button" @click="close">返回列表</button>
  </div>
  <form v-if="form" class="panel" @submit.prevent="save">
    <h2>来源与授权</h2>
    <div class="fields">
      <label>配置档名称<input ref="nameInput" v-model="form.name" required /></label
      ><label
        >类型<select v-model="form.kind">
          <option value="own">我的 App 配置</option>
          <option value="authorized">自定义授权配置</option>
        </select></label
      ><label
        >配置来源<input
          v-model="form.source"
          required
          placeholder="例如，自有应用的测试构建" /></label
      ><label
        >使用范围<input
          v-model="form.scope"
          required
          placeholder="允许使用的服务器或用途"
      /></label>
    </div>
    <h2>客户端配置</h2>
    <ClientFields v-model="form.client" /><label class="check"
      ><input
        v-model="form.authorized"
        type="checkbox"
        required
      />这是我的客户端，或已取得服务器对这些请求头的明确许可</label
    ><button class="primary" type="submit" :disabled="saving">保存配置档</button>
  </form>
  <section v-else-if="captureId" class="panel">
    <template v-if="captureError">
      <p role="alert">{{ captureError }}</p>
      <button type="button" @click="openCapture">重新读取</button>
      <a href="#capture">返回请求头采集</a>
    </template>
    <p v-else role="status">正在读取采集记录…</p>
  </section>
  <section v-else class="panel">
    <div v-if="!list.length" class="empty">
      <Files />
      <h3>暂无自定义配置档</h3>
      <p>可以手动创建，也可以从已脱敏的采集记录保存。</p>
    </div>
    <article v-for="p in list" :key="p.id" class="taskline">
      <div class="row">
        <div>
          <h3>{{ p.name }} <small v-if="p.default">系统默认</small></h3>
          <small>{{ p.source }} · {{ p.scope }}</small>
        </div>
        <small>{{ date(p.updated, true) }}</small>
      </div>
      <p>{{ p.client.user_agent }}</p>
      <div class="actions">
        <button @click="edit(p)">编辑</button
        ><button @click="op(p, 'copy')">复制</button
        ><button @click="op(p, 'default')">设为默认</button
        ><button @click="op(p, 'export')">导出</button
        ><button @click="op(p, 'delete')">删除</button>
      </div>
    </article>
  </section>
</template>
