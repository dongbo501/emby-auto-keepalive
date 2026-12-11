<script setup lang="ts">
import { ref, watch } from "vue";
const value = defineModel<any>({ required: true });
const raw = ref(""),
  error = ref(""),
  textarea = ref<HTMLTextAreaElement | null>(null);
watch(
  () => value.value,
  () => {
    raw.value = JSON.stringify(value.value.headers || {}, null, 2);
    error.value = "";
    textarea.value?.setCustomValidity("");
  },
  { immediate: true },
);
function parse(input: HTMLTextAreaElement) {
  try {
    const h = JSON.parse(raw.value || "{}");
    if (
      !h ||
      Array.isArray(h) ||
      typeof h !== "object" ||
      Object.values(h).some((v) => typeof v !== "string")
    )
      throw Error();
    value.value.headers = h;
    error.value = "";
  } catch {
    error.value = "请输入值为字符串的 JSON 对象";
  }
  input.setCustomValidity(error.value);
}
</script>
<template>
  <div class="fields">
    <label>客户端名称<input v-model="value.client" required /></label
    ><label>版本<input v-model="value.version" /></label
    ><label>设备名称<input v-model="value.device" /></label
    ><label
      >自定义设备标识<input
        v-model="value.device_id"
        placeholder="默认按服务器自动生成" /></label
    ><label class="span"
      >User-Agent<input v-model="value.user_agent" required /></label
    ><label class="span"
      >其他非敏感请求头（JSON）<textarea
        ref="textarea"
        v-model="raw"
        rows="4"
        spellcheck="false"
        @input="parse($event.target as HTMLTextAreaElement)"
      /></label
    ><small v-if="error" role="alert">{{ error }}</small>
  </div>
</template>
