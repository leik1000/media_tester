/* 右侧可收缩 AI 对话栏（Vue 3 组件 + deep-chat Web Component）。
 *
 * - 聊天界面（气泡 / 流式输出 / Markdown / 停止按钮）使用现成组件 deep-chat（web/vendor/deepChat.js）
 * - 会话、滚动摘要、长期记忆、模型配置全部由 media_tester 后端 /api/chat/* 处理
 * - deep-chat 通过自定义 handler 调本项目的 SSE 接口，API Key 不会进入浏览器
 */
(function () {
    const { ref, reactive, computed, watch, onMounted, onBeforeUnmount, nextTick } = Vue;

    const STORAGE = {
        open: 'mtChatOpen',
        model: 'mtChatModel',
        conversation: 'mtChatConversationId',
    };

    const storageGet = (key, fallback) => {
        try {
            const value = localStorage.getItem(key);
            return value === null ? fallback : value;
        } catch (e) {
            return fallback;
        }
    };
    const storageSet = (key, value) => {
        try { localStorage.setItem(key, value); } catch (e) { /* ignore */ }
    };

    const parseModelValue = (value) => {
        const raw = String(value || '');
        const index = raw.indexOf('::');
        if (index < 0) return { provider: '', model: '' };
        return { provider: raw.slice(0, index), model: raw.slice(index + 2) };
    };

    const formatTokens = (value) => {
        const number = Number(value || 0);
        if (!number) return '0';
        if (number >= 1000) return (number / 1000).toFixed(number >= 10000 ? 0 : 1) + 'k';
        return String(number);
    };

    const formatBytes = (value) => {
        const number = Number(value || 0);
        if (!number) return '0 B';
        if (number >= 1024 * 1024) return (number / (1024 * 1024)).toFixed(2) + ' MB';
        if (number >= 1024) return Math.round(number / 1024) + ' KB';
        return Math.round(number) + ' B';
    };

    const MAX_IMAGE_FILES_HARD_LIMIT = 8;
    const MAX_IMAGE_ORIGINAL_BYTES = 20 * 1024 * 1024;

    const DEEP_CHAT_AUXILIARY_STYLE = `
        :host {
            display: block !important;
            height: 100% !important;
            width: 100% !important;
            background: transparent !important;
            border: none !important;
            font-family: Inter, system-ui, sans-serif !important;
            font-size: 13px !important;
            color: #e2e8f0 !important;
        }
        #container { background: transparent !important; height: 100% !important; }
        #chat-view { background: transparent !important; }
        #messages { padding: 4px 10px 2px !important; }
        .outer-message-container { background: transparent !important; }
        .message-bubble { max-width: 88% !important; line-height: 1.6 !important; font-size: 13px !important; }
        .user-message-text { background-color: #4f46e5 !important; color: #ffffff !important; border-radius: 12px !important; }
        .ai-message-text { background-color: rgba(255, 255, 255, 0.065) !important; color: #e2e8f0 !important; border-radius: 12px !important; }
        .ai-message-text a { color: #a5b4fc !important; }
        .image-message { background-color: transparent !important; padding: 0 !important; }
        .image-message > *, .image-message > * > * { border-radius: 10px !important; }
        .image-message img { max-height: 150px !important; width: auto !important; max-width: 100% !important; object-fit: cover !important; border-radius: 10px !important; }
        #file-attachment-container {
            background-color: rgba(15, 23, 42, 0.92) !important;
            border: 1px solid rgba(129, 140, 248, 0.35) !important;
            border-radius: 12px !important;
            box-shadow: 0 -8px 24px rgba(0, 0, 0, 0.35) !important;
            top: -3.35em !important;
            left: 4% !important;
            width: calc(92% - 8px) !important;
            height: 3.35em !important;
            padding: 0 6px !important;
            box-sizing: border-box !important;
        }
        #file-attachment-container:has(.gallery-ref) { display: block !important; }
        #file-attachment-container:not(:has(.file-attachment)) { display: none !important; }
        .gallery-ref .remove-file-attachment-button { padding: 0; font: inherit; }
        .file-attachment {
            background-color: rgba(255, 255, 255, 0.1) !important;
            border: 1px solid rgba(255, 255, 255, 0.18) !important;
            border-radius: 10px !important;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3) !important;
            margin-top: 3px !important;
            margin-bottom: 0 !important;
            margin-inline-end: 8px !important;
            width: 2.75em !important;
            height: 2.75em !important;
        }
        .image-attachment { border-radius: 9px !important; }
        .remove-file-attachment-button {
            background-color: #0f172a !important;
            border-color: rgba(255, 255, 255, 0.35) !important;
        }
        .remove-file-attachment-button .x-icon { color: #e2e8f0 !important; }
        .ai-message-text pre, .user-message-text pre {
            background: rgba(0, 0, 0, 0.45) !important;
            border-radius: 6px !important;
            padding: 8px !important;
            overflow-x: auto !important;
            color: #e2e8f0 !important;
        }
        .ai-message-text code, .user-message-text code {
            background: rgba(0, 0, 0, 0.35) !important;
            border-radius: 4px !important;
            padding: 1px 4px !important;
            color: #c7d2fe !important;
        }
        .ai-message-text pre > code {
            display: block;
            white-space: pre-wrap;
            overflow-wrap: anywhere;
        }
        .mt-copy-block {
            display: block;
            margin: 0 0 8px auto;
            padding: 4px 9px;
            border: 1px solid rgba(165, 180, 252, 0.3);
            border-radius: 5px;
            background: rgba(99, 102, 241, 0.16);
            color: #c7d2fe;
            font: 12px/1.5 system-ui, sans-serif;
            cursor: pointer;
            white-space: nowrap;
        }
        .mt-copy-block:hover { background: rgba(99, 102, 241, 0.32); }
        .mt-copy-block:focus-visible { outline: 2px solid #a5b4fc; outline-offset: 2px; }
        .error-message-text {
            background-color: rgba(127, 29, 29, 0.55) !important;
            color: #fecaca !important;
            border: 1px solid rgba(248, 113, 113, 0.25) !important;
        }
        #input { background: transparent !important; }
        #text-input-container {
            background-color: rgba(0, 0, 0, 0.25) !important;
            border: 1px solid rgba(255, 255, 255, 0.1) !important;
            border-radius: 10px !important;
            box-shadow: none !important;
            width: 92% !important;
            margin-top: 6px !important;
            margin-bottom: 8px !important;
        }
        #text-input { color: #f1f5f9 !important; font-size: 13px !important; }
        #text-input:empty:before { color: #64748b !important; }
        #submit-icon { filter: none !important; opacity: 0.85; }
        ::-webkit-scrollbar { width: 6px; height: 6px; }
        ::-webkit-scrollbar-thumb { background-color: rgba(255, 255, 255, 0.16); border-radius: 5px; }
        ::-webkit-scrollbar-track { background-color: transparent; }
        @media (max-width: 1023px), (pointer: coarse) and (max-height: 540px) {
            .message-bubble, #text-input, #text-input-container { font-size: 16px !important; }
            .mt-copy-block { min-height: 44px; padding-inline: 14px; font-size: 14px; }
            .ai-message-text pre > code { font: 15px/1.6 system-ui, sans-serif; }
        }
    `;

    window.MediaTesterChat = {
        name: 'chat-panel',
        props: { mobile: Boolean, prefs: Object },
        emits: ['submitted'],
        components: { CreationTray: window.CreationTray },
        setup() {
            const tray = ref(null);
            const mode = ref(storageGet('mt.creation.mode', 'confirm'));
            watch(mode, value => storageSet('mt.creation.mode', value));
            const open = ref(storageGet(STORAGE.open, '0') === '1');
            const providers = ref([]);
            const modelsLoaded = ref(false);
            const modelsLoading = ref(false);
            const modelsError = ref('');
            const selectedModel = ref(storageGet(STORAGE.model, ''));
            const conversations = ref([]);
            const currentId = ref(storageGet(STORAGE.conversation, ''));
            const currentConversation = ref(null);
            const loadedMessages = ref([]);
            const panel = ref('');
            const panelTab = ref('memory');
            const streaming = ref(false);
            const statusText = ref('');
            const chatEl = ref(null);
            const panelRoot = ref(null);
            const dragActive = ref(false);
            const galleryRefs = ref([]);
            // Deep Chat clears its own attachment DOM on submit. Keep gallery IDs in Vue,
            // and render only their thumbnails using the same classes as local attachments.
            const syncGalleryCards = () => {
                const el = chatEl.value;
                const tray = el?.shadowRoot?.querySelector('#file-attachment-container');
                if (!tray) return;
                tray.querySelectorAll('.gallery-ref').forEach(node => node.remove());
                const fragment = document.createDocumentFragment();
                galleryRefs.value.forEach((item, i) => {
                    const card = document.createElement('div');
                    card.className = 'file-attachment gallery-ref';
                    const image = new Image();
                    image.className = 'image-attachment';
                    image.draggable = false;
                    image.alt = `图${i+1}`;
                    if (item.thumbnailUrl) image.src = item.thumbnailUrl;
                    const remove = document.createElement('button');
                    remove.type = 'button';
                    remove.className = 'remove-file-attachment-button';
                    remove.setAttribute('aria-label', `移除画廊图片 ${i+1}`);
                    remove.innerHTML = '<span class="x-icon">×</span>';
                    remove.onclick = () => galleryRefs.value.splice(i, 1);
                    card.append(image, remove);
                    fragment.append(card);
                });
                tray.prepend(fragment);
                el._validationHandler?.();
            };
            watch(galleryRefs, syncGalleryCards, { deep: true, flush: 'post' });
            watch(currentId, (id, previous) => {
                if (previous || !streaming.value) galleryRefs.value = [];
            });
            const attachNotice = ref('');
            let attachNoticeTimer = null;

            const footerInfo = reactive({
                contextUsed: 0,
                lastUsage: null,
                memoriesAdded: 0,
            });

            const memories = ref([]);
            const newMemory = ref('');
            const settingsForm = reactive({
                system_prompt: '',
                auto_summary: true,
                auto_memory: true,
                summary_model: '',
                context_tokens: 32000,
                image_max_side: 1568,
                image_quality: 85,
                image_max_count: 4,
                image_history_count: 6,
            });
            const settingsLoaded = ref(false);
            const settingsSaving = ref(false);
            const settingsMessage = ref('');

            let currentAbort = null;

            const availableProviders = computed(() => (providers.value || [])
                .filter(provider => provider.configured && Array.isArray(provider.models) && provider.models.length));
            const allModels = computed(() => availableProviders.value.flatMap(provider =>
                provider.models.map(model => ({
                    value: `${provider.id}::${model}`,
                    label: `${provider.label} / ${model}`,
                    provider: provider.id,
                    model,
                }))
            ));
            const modelOptions = computed(() => {
                const options = [...allModels.value];
                const current = selectedModel.value;
                if (current && !options.some(item => item.value === current)) {
                    const meta = parseModelValue(current);
                    if (meta.provider && meta.model) {
                        const provider = (providers.value || []).find(item => item.id === meta.provider);
                        options.unshift({
                            value: current,
                            label: `${provider ? provider.label : meta.provider} / ${meta.model}（当前会话）`,
                            provider: meta.provider,
                            model: meta.model,
                        });
                    }
                }
                return options;
            });
            const hasModels = computed(() => allModels.value.length > 0);
            const modelErrors = computed(() => (providers.value || [])
                .filter(provider => provider.configured && provider.error)
                .map(provider => `${provider.label}：${provider.error}`));
            const currentTitle = computed(() => {
                const conv = currentConversation.value;
                if (conv && conv.title && conv.title !== '新对话') return conv.title;
                return 'AI 对话';
            });

            const api = async (path, options = {}) => {
                const response = await fetch(path, {
                    ...options,
                    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
                });
                if (response.status === 401) {
                    window.location.href = '/login';
                    throw new Error('请先登录');
                }
                const data = await response.json().catch(() => ({}));
                if (!response.ok) {
                    throw new Error(data.detail || data.message || `请求失败（${response.status}）`);
                }
                return data;
            };

            // ------------------------------------------------------------------ models
            const loadModels = async () => {
                modelsLoading.value = true;
                modelsError.value = '';
                try {
                    const data = await api('/api/chat/models');
                    providers.value = Array.isArray(data.providers) ? data.providers : [];
                    const validValues = allModels.value.map(item => item.value);
                    const conv = currentConversation.value;
                    if (!validValues.includes(selectedModel.value)) {
                        if (conv && conv.provider && conv.model) {
                            selectedModel.value = `${conv.provider}::${conv.model}`;
                        } else if (validValues.length) {
                            selectedModel.value = validValues[0];
                        }
                    }
                } catch (error) {
                    modelsError.value = error.message || '读取模型配置失败';
                } finally {
                    modelsLoading.value = false;
                    modelsLoaded.value = true;
                }
            };

            // ------------------------------------------------------------------ conversations
            const loadConversations = async () => {
                try {
                    const data = await api('/api/chat/conversations');
                    conversations.value = Array.isArray(data.conversations) ? data.conversations : [];
                } catch (error) {
                    console.error('加载会话列表失败', error);
                }
            };

            // deep-chat 创建后约 20ms 才完成首次渲染；未渲染前调用 addMessage/clearMessages 会无效或报错
            const waitForChatRender = async (timeoutMs = 2000) => {
                const startedAt = Date.now();
                while (Date.now() - startedAt < timeoutMs) {
                    const el = chatEl.value;
                    if (el && (el._hasBeenRendered || el.shadowRoot && el.shadowRoot.querySelector('#messages'))) {
                        return true;
                    }
                    await new Promise(resolve => setTimeout(resolve, 30));
                }
                return false;
            };

            const renderMessages = async (messages) => {
                await nextTick();
                await waitForChatRender();
                const el = chatEl.value;
                if (!el) return;
                if (typeof el.clearMessages === 'function') {
                    try { el.clearMessages(); } catch (error) { console.error(error); }
                }
                if (typeof el.addMessage !== 'function') return;
                (messages || []).forEach(message => {
                    const text = String(message.content || '').trim();
                    const attachments = Array.isArray(message.attachments) ? message.attachments : [];
                    if (message.role === 'user') {
                        const files = attachments
                            .filter(att => att && att.url)
                            .map(att => ({ src: att.url, type: 'image', name: att.name || 'image.jpg' }));
                        if (!text && !files.length) return;
                        const payload = { role: 'user', text };
                        if (files.length) payload.files = files;
                        el.addMessage(payload);
                        return;
                    }
                    if (message.role === 'assistant') {
                        if (!text && !message.error) return;
                        if (text) el.addMessage({ role: 'ai', text });
                        if (message.error) el.addMessage({ role: 'ai', text: `⚠️ ${message.error}` });
                    }
                });
            };

            const openConversation = async (id) => {
                if (!id) return;
                try {
                    const data = await api(`/api/chat/conversations/${encodeURIComponent(id)}`);
                    currentId.value = id;
                    storageSet(STORAGE.conversation, id);
                    currentConversation.value = data.conversation || null;
                    loadedMessages.value = Array.isArray(data.messages) ? data.messages : [];
                    const conv = data.conversation || {};
                    if (conv.provider && conv.model) {
                        selectedModel.value = `${conv.provider}::${conv.model}`;
                    }
                    const lastAssistant = [...loadedMessages.value].reverse().find(item => item.role === 'assistant');
                    footerInfo.lastUsage = lastAssistant && (lastAssistant.prompt_tokens || lastAssistant.completion_tokens)
                        ? { prompt_tokens: lastAssistant.prompt_tokens, completion_tokens: lastAssistant.completion_tokens }
                        : null;
                    footerInfo.contextUsed = footerInfo.lastUsage
                        ? Number(footerInfo.lastUsage.prompt_tokens || 0) + Number(footerInfo.lastUsage.completion_tokens || 0)
                        : 0;
                    statusText.value = '';
                    panel.value = '';
                    await renderMessages(loadedMessages.value);
                    await scrollChatToBottom();
                } catch (error) {
                    if (String(error.message || '').includes('会话不存在')) {
                        newConversation();
                    } else {
                        statusText.value = error.message || '加载会话失败';
                    }
                }
            };

            // 只刷新内存里的消息列表（不重绘当前界面），用于收起/展开后恢复显示与刷新标题
            const refreshLoadedMessages = async () => {
                if (!currentId.value) return;
                const id = currentId.value;
                try {
                    const data = await api(`/api/chat/conversations/${encodeURIComponent(id)}`);
                    if (currentId.value !== id) return;
                    currentConversation.value = data.conversation || null;
                    loadedMessages.value = Array.isArray(data.messages) ? data.messages : [];
                } catch (error) {
                    console.error('刷新会话失败', error);
                }
            };

            const reloadCurrentConversation = async () => {
                if (!currentId.value) return;
                await refreshLoadedMessages();
                await renderMessages(loadedMessages.value);
            };

            const newConversation = () => {
                if (streaming.value) {
                    statusText.value = '正在生成回答，请先停止后再新建会话';
                    return;
                }
                galleryRefs.value = [];
                currentId.value = '';
                storageSet(STORAGE.conversation, '');
                currentConversation.value = null;
                loadedMessages.value = [];
                footerInfo.contextUsed = 0;
                footerInfo.lastUsage = null;
                footerInfo.memoriesAdded = 0;
                statusText.value = '';
                panel.value = '';
                renderMessages([]);
                if (chatEl.value && typeof chatEl.value.focusInput === 'function') {
                    try { chatEl.value.focusInput(); } catch (error) { /* ignore */ }
                }
            };

            const ensureConversation = async () => {
                if (currentId.value) return currentId.value;
                let meta = parseModelValue(selectedModel.value);
                if (!meta.provider || !meta.model) {
                    const first = allModels.value[0];
                    if (!first) {
                        throw new Error('尚未配置可用的对话模型，请先在“系统配置”中填写 DeepSeek 或 GPT 的 Base URL 与 API Key');
                    }
                    meta = { provider: first.provider, model: first.model };
                    selectedModel.value = first.value;
                }
                const data = await api('/api/chat/conversations', {
                    method: 'POST',
                    body: JSON.stringify({ provider: meta.provider, model: meta.model }),
                });
                currentId.value = data.conversation.id;
                storageSet(STORAGE.conversation, currentId.value);
                currentConversation.value = data.conversation;
                loadConversations();
                return currentId.value;
            };

            const renameConversation = async (conversation) => {
                const title = window.prompt('重命名会话', conversation.title || '');
                if (title === null) return;
                const trimmed = title.trim();
                if (!trimmed) return;
                try {
                    const data = await api(`/api/chat/conversations/${encodeURIComponent(conversation.id)}`, {
                        method: 'PATCH',
                        body: JSON.stringify({ title: trimmed }),
                    });
                    await loadConversations();
                    if (currentConversation.value && currentConversation.value.id === conversation.id) {
                        currentConversation.value = { ...currentConversation.value, ...(data.conversation || {}) };
                    }
                } catch (error) {
                    window.alert(error.message || '重命名失败');
                }
            };

            const removeConversation = async (conversation) => {
                if (!window.confirm(`确定删除会话“${conversation.title || '新对话'}”吗？`)) return;
                try {
                    await api(`/api/chat/conversations/${encodeURIComponent(conversation.id)}`, { method: 'DELETE' });
                    await loadConversations();
                    if (currentId.value === conversation.id) {
                        currentId.value = '';
                        storageSet(STORAGE.conversation, '');
                        currentConversation.value = null;
                        loadedMessages.value = [];
                        footerInfo.lastUsage = null;
                        footerInfo.contextUsed = 0;
                        renderMessages([]);
                    }
                } catch (error) {
                    window.alert(error.message || '删除失败');
                }
            };

            // ------------------------------------------------------------------ memories & settings
            const loadMemories = async () => {
                try {
                    const data = await api('/api/chat/memories');
                    memories.value = Array.isArray(data.memories) ? data.memories : [];
                } catch (error) {
                    console.error('加载记忆失败', error);
                }
            };

            const addMemory = async () => {
                const content = newMemory.value.trim();
                if (!content) return;
                try {
                    await api('/api/chat/memories', { method: 'POST', body: JSON.stringify({ content }) });
                    newMemory.value = '';
                    await loadMemories();
                } catch (error) {
                    window.alert(error.message || '添加记忆失败');
                }
            };

            const toggleMemory = async (memory) => {
                try {
                    const data = await api(`/api/chat/memories/${memory.id}`, {
                        method: 'PATCH',
                        body: JSON.stringify({ enabled: !memory.enabled }),
                    });
                    memory.enabled = data.memory ? data.memory.enabled : (memory.enabled ? 0 : 1);
                } catch (error) {
                    window.alert(error.message || '更新记忆失败');
                }
            };

            const deleteMemory = async (memory) => {
                try {
                    await api(`/api/chat/memories/${memory.id}`, { method: 'DELETE' });
                    await loadMemories();
                } catch (error) {
                    window.alert(error.message || '删除记忆失败');
                }
            };

            const loadSettings = async () => {
                try {
                    const data = await api('/api/chat/settings');
                    Object.assign(settingsForm, data.settings || {});
                    settingsLoaded.value = true;
                } catch (error) {
                    console.error('加载对话设置失败', error);
                }
            };

            const saveSettings = async () => {
                settingsSaving.value = true;
                settingsMessage.value = '';
                try {
                    const data = await api('/api/chat/settings', { method: 'PUT', body: JSON.stringify({ ...settingsForm }) });
                    Object.assign(settingsForm, data.settings || {});
                    settingsMessage.value = '已保存';
                    setTimeout(() => { settingsMessage.value = ''; }, 2000);
                } catch (error) {
                    settingsMessage.value = error.message || '保存失败';
                } finally {
                    settingsSaving.value = false;
                }
            };

            // ------------------------------------------------------------------ streaming
            const summarizeCompression = (attachments) => {
                const items = (attachments || []).filter(att => att && Number(att.original_size) > 0);
                if (!items.length) return '';
                const original = items.reduce((sum, att) => sum + Number(att.original_size || 0), 0);
                const compressed = items.reduce((sum, att) => sum + Number(att.size_bytes || 0), 0);
                return `图片已压缩：${formatBytes(original)} → ${formatBytes(compressed)}（${items.length} 张）`;
            };

            const runStream = async (content, files, controller, signals) => {
                const refs = galleryRefs.value.slice();
                const galleryIds = refs.map(item => item.taskId);
                streaming.value = true;
                statusText.value = '';
                let conversationId = '';
                let receivedText = false;
                const eventState = { summaryUpdated: false, memoriesAdded: 0, imageStatus: '' };
                // deep-chat 流式模式：纯 error 响应（尚未收到任何文本）会触发组件内部 “No valid stream events”
                // 异常并吞掉错误气泡，因此未输出文本时把错误作为普通 AI 气泡（⚠️ 前缀）展示。
                const showStreamError = (message) => {
                    const text = String(message || '生成失败，请稍后重试');
                    if (receivedText) {
                        signals.onResponse({ error: text });
                    } else {
                        receivedText = true;
                        signals.onResponse({ text: `⚠️ ${text}` });
                    }
                };
                try {
                    conversationId = await ensureConversation();
                    const meta = parseModelValue(selectedModel.value);
                    const requestOptions = {
                        method: 'POST',
                        signal: controller.signal,
                    };
                    const attachedFiles = Array.isArray(files) ? files : [];
                    if (attachedFiles.length) {
                        // 带图片：multipart/form-data（content + files），由后端统一压缩后落盘
                        const form = new FormData();
                        form.append('content', content || '');
                        galleryIds.forEach(id => form.append('gallery_task_ids', id));
                        if (meta.provider) form.append('provider', meta.provider);
                        if (meta.model) form.append('model', meta.model);
                        attachedFiles.forEach(file => form.append('files', file, file.name || 'image.png'));
                        requestOptions.body = form;
                        statusText.value = '正在上传并压缩图片…';
                    } else {
                        requestOptions.headers = { 'Content-Type': 'application/json' };
                        requestOptions.body = JSON.stringify({
                            content, gallery_task_ids: galleryIds,
                            provider: meta.provider || undefined,
                            model: meta.model || undefined,
                        });
                    }
                    requestOptions.headers = { ...requestOptions.headers, 'X-Creation-Mode': mode.value };
                    const response = await fetch(`/api/chat/conversations/${encodeURIComponent(conversationId)}/messages`, requestOptions);
                    if (!response.ok) {
                        const data = await response.json().catch(() => ({}));
                        throw new Error(data.detail || data.message || `请求失败（${response.status}）`);
                    }
                    if (signals.onOpen) signals.onOpen();
                    const reader = response.body.getReader();
                    const decoder = new TextDecoder('utf-8');
                    let buffer = '';
                    const handleEvent = (event) => {
                        if (!event || typeof event !== 'object') return;
                        if (event.type === 'meta') {
                            if (event.conversation) {
                                currentConversation.value = { ...(currentConversation.value || {}), ...event.conversation };
                            }
                            if (Array.isArray(event.attachments) && event.attachments.length) {
                                if (refs.length && currentId.value === conversationId) {
                                    galleryRefs.value = galleryRefs.value.filter(item => !refs.includes(item));
                                    eventState.attachments = event.attachments;
                                }
                                eventState.imageStatus = summarizeCompression(event.attachments);
                                if (eventState.imageStatus) statusText.value = eventState.imageStatus;
                            }
                            if (event.summary_updated) eventState.summaryUpdated = true;
                            if (event.memories_added) {
                                eventState.memoriesAdded += Number(event.memories_added) || 0;
                                footerInfo.memoriesAdded = eventState.memoriesAdded;
                            }
                        } else if (event.type === 'creation') {
                            tray.value?.receive(conversationId, event);
                        } else if (event.type === 'status') {
                            statusText.value = event.message || '';
                        } else if (event.type === 'delta') {
                            if (event.text) {
                                receivedText = true;
                                signals.onResponse({ text: event.text });
                            }
                        } else if (event.type === 'usage') {
                            const promptTokens = Number(event.prompt_tokens || 0);
                            const completionTokens = Number(event.completion_tokens || 0);
                            if (promptTokens || completionTokens) {
                                footerInfo.lastUsage = { prompt_tokens: promptTokens, completion_tokens: completionTokens };
                                footerInfo.contextUsed = promptTokens + completionTokens;
                            }
                        } else if (event.type === 'error') {
                            showStreamError(event.message);
                        } else if (event.type === 'done') {
                            if (event.conversation) {
                                currentConversation.value = { ...(currentConversation.value || {}), ...event.conversation };
                            }
                            const usage = event.usage || {};
                            const promptTokens = Number(usage.prompt_tokens || 0);
                            const completionTokens = Number(usage.completion_tokens || 0);
                            if (promptTokens || completionTokens) {
                                footerInfo.lastUsage = { prompt_tokens: promptTokens, completion_tokens: completionTokens };
                                footerInfo.contextUsed = promptTokens + completionTokens;
                            }
                        }
                    };
                    while (true) {
                        const { value, done } = await reader.read();
                        if (done) break;
                        buffer += decoder.decode(value, { stream: true });
                        let boundary = buffer.indexOf('\n\n');
                        while (boundary >= 0) {
                            const rawEvent = buffer.slice(0, boundary);
                            buffer = buffer.slice(boundary + 2);
                            rawEvent.split('\n').forEach(line => {
                                if (!line.startsWith('data:')) return;
                                try {
                                    handleEvent(JSON.parse(line.slice(5).trim()));
                                } catch (error) { /* ignore malformed event */ }
                            });
                            boundary = buffer.indexOf('\n\n');
                        }
                    }
                    if (signals.onClose) signals.onClose();
                    // Deep Chat inserts files before the next bubble, which only exists after a reply.
                    if (eventState.attachments) {
                        const el = chatEl.value;
                        requestAnimationFrame(() => {
                            if (!el || el !== chatEl.value || currentId.value !== conversationId) return;
                            const messages = el.getMessages();
                            const index = messages.map(m => m.role).lastIndexOf('user');
                            if (index < 0 || index + 1 >= messages.length) return;
                            const images = eventState.attachments.map(a => ({type:'image', src:a.url, name:a.filename}));
                            el.updateMessage({role:'user', text:content, files:images}, index);
                        });
                    }
                    const statusParts = [];
                    if (eventState.imageStatus) statusParts.push(eventState.imageStatus);
                    if (eventState.summaryUpdated) {
                        statusParts.push(eventState.memoriesAdded
                            ? `已压缩较早对话为摘要，并新增 ${eventState.memoriesAdded} 条长期记忆`
                            : '已压缩较早对话为摘要');
                        loadMemories();
                    } else if (eventState.memoriesAdded) {
                        statusParts.push(`新增 ${eventState.memoriesAdded} 条长期记忆`);
                        loadMemories();
                    }
                    if (statusParts.length) statusText.value = statusParts.join('；');
                    loadConversations();
                } catch (error) {
                    if (error && error.name === 'AbortError') {
                        try { if (signals.onClose) signals.onClose(); } catch (closeError) { /* ignore */ }
                        statusText.value = '已停止生成';
                        if (conversationId) {
                            const targetId = conversationId;
                            setTimeout(() => {
                                if (currentId.value === targetId) reloadCurrentConversation();
                            }, 500);
                        }
                    } else {
                        try { if (signals.onOpen) signals.onOpen(); } catch (openError) { /* ignore */ }
                        try { showStreamError(error && error.message ? error.message : '网络错误，请稍后重试'); } catch (responseError) { /* ignore */ }
                        try { if (signals.onClose) signals.onClose(); } catch (closeError) { /* ignore */ }
                    }
                } finally {
                    if (currentAbort === controller) currentAbort = null;
                    if (galleryRefs.value.length) syncGalleryCards();
                    streaming.value = false;
                    // 同步最新的消息列表，收起再展开 / 切换会话后可完整回放（含已停止 / 出错的那条）
                    refreshLoadedMessages();
                }
            };

            const rejectChatRequest = (signals, message) => {
                try { if (signals.onOpen) signals.onOpen(); } catch (error) { /* ignore */ }
                try { signals.onResponse({ text: `⚠️ ${message}` }); } catch (error) { /* ignore */ }
                try { if (signals.onClose) signals.onClose(); } catch (error) { /* ignore */ }
            };

            const handleChatRequest = (body, signals) => {
                // deep-chat 带图片附件时 handler 收到 FormData（files + message1..N JSON 字符串），纯文本时为 {messages: [...]}
                const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
                let messages = [];
                let files = [];
                if (isFormData) {
                    files = Array.from(body.getAll('files') || []).filter(file => file && typeof file === 'object' && typeof file.name === 'string');
                    const entries = [];
                    Array.from(body.keys()).forEach(key => {
                        const match = /^message(\d+)$/.exec(String(key));
                        if (!match) return;
                        entries.push({ index: Number(match[1]), raw: body.get(key) });
                    });
                    entries.sort((a, b) => a.index - b.index);
                    entries.forEach(entry => {
                        try {
                            const parsed = JSON.parse(String(entry.raw || ''));
                            if (parsed && typeof parsed === 'object') messages.push(parsed);
                        } catch (error) { /* ignore malformed message */ }
                    });
                } else {
                    messages = Array.isArray(body && body.messages) ? body.messages : [];
                }
                let content = '';
                for (let index = messages.length - 1; index >= 0; index -= 1) {
                    const message = messages[index];
                    if (message && message.role === 'user' && String(message.text || '').trim()) {
                        content = String(message.text || '').trim();
                        break;
                    }
                }
                if (!content && !isFormData && body && body.text) content = String(body.text || '').trim();
                if (!content && !files.length && !galleryRefs.value.length) {
                    rejectChatRequest(signals, '消息不能为空');
                    return;
                }
                if (files.length || galleryRefs.value.length) {
                    const maxCount = Number(settingsForm.image_max_count) || 4;
                    if (files.length + galleryRefs.value.length > maxCount) {
                        rejectChatRequest(signals, `每条消息最多支持 ${maxCount} 张图片（可在“记忆与设置 → 对话设置”中调整）`);
                        return;
                    }
                    const oversized = files.find(file => Number(file.size || 0) > MAX_IMAGE_ORIGINAL_BYTES);
                    if (oversized) {
                        rejectChatRequest(signals, `图片“${oversized.name}”超过 20 MB，请压缩或更换后再发送`);
                        return;
                    }
                }
                const controller = new AbortController();
                currentAbort = controller;
                if (signals.stopClicked) {
                    signals.stopClicked.listener = () => {
                        try { controller.abort(); } catch (error) { /* ignore */ }
                    };
                }
                runStream(content, files, controller, signals);
            };

            // ------------------------------------------------------------------ drag & drop images
            // Gallery references are independent of local file uploads.
            const showAttachNotice = (message) => {
                attachNotice.value = String(message || '');
                if (attachNoticeTimer) {
                    clearTimeout(attachNoticeTimer);
                    attachNoticeTimer = null;
                }
                if (attachNotice.value) {
                    attachNoticeTimer = setTimeout(() => {
                        attachNotice.value = '';
                        attachNoticeTimer = null;
                    }, 4000);
                }
            };


            const focusChatInput = () => {
                const el = chatEl.value;
                if (el && typeof el.focusInput === 'function') {
                    try { el.focusInput(); } catch (error) { /* ignore */ }
                }
            };

            const injectFilesIntoDeepChat = (files) => {
                const el = chatEl.value;
                const dropTarget = el && el.shadowRoot ? el.shadowRoot.querySelector('#drag-and-drop') : null;
                const list = Array.from(files || []).filter(Boolean);
                if (!dropTarget || !list.length) return false;
                try {
                    if (typeof dropTarget.ondrop === 'function') {
                        dropTarget.ondrop({ preventDefault() {}, dataTransfer: { files: list } });
                        return true;
                    }
                } catch (error) {
                    console.error('注入图片附件失败', error);
                }
                try {
                    if (typeof DataTransfer !== 'undefined' && typeof DragEvent !== 'undefined') {
                        const transfer = new DataTransfer();
                        list.forEach(file => transfer.items.add(file));
                        dropTarget.dispatchEvent(new DragEvent('drop', { bubbles: false, cancelable: true, dataTransfer: transfer }));
                        return true;
                    }
                } catch (error) {
                    console.error('派发拖放事件失败', error);
                }
                return false;
            };

            const countPendingAttachments = () => {
                const el = chatEl.value;
                const container = el && el.shadowRoot ? el.shadowRoot.querySelector('#file-attachment-container') : null;
                return container ? container.querySelectorAll('.file-attachment:not(.gallery-ref)').length : 0;
            };


            const addFilesToChat = (files) => {
                const list = Array.from(files || []).filter(file => file && typeof file === 'object');
                if (!list.length) return false;
                const imageFiles = list.filter(file => {
                    const type = String(file.type || '');
                    return type.startsWith('image/') || /\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(String(file.name || ''));
                });
                if (!imageFiles.length) {
                    showAttachNotice('对话只支持添加图片');
                    return false;
                }
                const maxCount = Math.max(1, Number(settingsForm.image_max_count) || 4);
                const remaining = maxCount - countPendingAttachments() - galleryRefs.value.length;
                if (remaining <= 0) {
                    showAttachNotice(`每条消息最多支持 ${maxCount} 张图片`);
                    return false;
                }
                const accepted = imageFiles.slice(0, remaining);
                if (!injectFilesIntoDeepChat(accepted)) {
                    showAttachNotice('对话组件尚未准备好，请稍后重试');
                    return false;
                }
                if (imageFiles.length > accepted.length) {
                    showAttachNotice(`每条消息最多支持 ${maxCount} 张图片，已忽略多余的 ${imageFiles.length - accepted.length} 张`);
                } else if (list.length > imageFiles.length) {
                    showAttachNotice(`已忽略 ${list.length - imageFiles.length} 个非图片文件`);
                }
                focusChatInput();
                return true;
            };

            const hasTransferType = (event, type) => {
                const transfer = event && event.dataTransfer;
                if (!transfer) return false;
                try {
                    return Array.from(transfer.types || []).includes(type);
                } catch (error) {
                    return false;
                }
            };

            const isGalleryTransfer = (event) => (
                hasTransferType(event, 'application/x-media-tester-image') || hasTransferType(event, 'application/x-media-tester-url')
            );

            const parseGalleryTransfer = (transfer) => {
                if (!transfer) return null;
                const raw = transfer.getData('application/x-media-tester-image');
                if (raw) {
                    try {
                        const data = JSON.parse(raw);
                        if (data && typeof data === 'object' && (data.url || data.taskId)) return data;
                    } catch (error) { /* fall through to url */ }
                }
                const url = String(transfer.getData('application/x-media-tester-url') || '').trim();
                return url ? { url } : null;
            };

            const onPanelDragEnter = (event) => {
                if (!open.value) return;
                if (isGalleryTransfer(event) || hasTransferType(event, 'Files')) {
                    dragActive.value = true;
                }
            };

            const onPanelDragOver = (event) => {
                if (!open.value) return;
                if (!isGalleryTransfer(event) && !hasTransferType(event, 'Files')) return;
                event.preventDefault();
                if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
                if (!dragActive.value) dragActive.value = true;
            };

            const onPanelDragLeave = (event) => {
                if (!dragActive.value) return;
                const root = panelRoot.value;
                if (root) {
                    const rect = root.getBoundingClientRect();
                    const inside = event.clientX > rect.left && event.clientX < rect.right
                        && event.clientY > rect.top && event.clientY < rect.bottom;
                    if (inside) return;
                }
                dragActive.value = false;
            };

            const handleGalleryDrop = transfer => attachGalleryImage(parseGalleryTransfer(transfer));
            const attachGalleryImage = item => {
                if (!item?.taskId) return showAttachNotice('请拖入画廊中的图片');
                const limit = Number(settingsForm.image_max_count) || 4;
                if (!galleryRefs.value.some(ref => ref.taskId === item.taskId)) {
                    if (galleryRefs.value.length + countPendingAttachments() >= limit) {
                        return showAttachNotice(`每条消息最多支持 ${limit} 张图片`);
                    }
                    galleryRefs.value.push({taskId:item.taskId, thumbnailUrl:item.thumbnailUrl});
                }
                panel.value = '';
                window.dispatchEvent(new CustomEvent('mt:chat-image-attached'));
                nextTick(focusChatInput);
            };

            const onPanelDrop = (event) => {
                dragActive.value = false;
                if (!open.value) return;
                const transfer = event && event.dataTransfer;
                if (!transfer) return;
                if (isGalleryTransfer(event)) {
                    event.preventDefault();
                    event.stopPropagation();
                    handleGalleryDrop(transfer);
                    return;
                }
                if (transfer.files && transfer.files.length) {
                    // 落在 deep-chat 自带的拖放层上时，原生逻辑已经处理过，避免重复添加
                    const path = typeof event.composedPath === 'function' ? event.composedPath() : [];
                    if (path.some(node => node && node.id === 'drag-and-drop')) return;
                    event.preventDefault();
                    addFilesToChat(Array.from(transfer.files));
                }
            };

            // ------------------------------------------------------------------ deep-chat element
            const configureDeepChat = (el) => {
                el.validateInput = (text, files) => Boolean(text?.trim() || files?.length || galleryRefs.value.length);
                el.chatStyle = {
                    backgroundColor: 'transparent',
                    border: 'none',
                    borderRadius: '0px',
                    padding: '0px',
                    height: '100%',
                    width: '100%',
                };
                el.connect = {
                    stream: true,
                    handler: (body, signals) => handleChatRequest(body, signals),
                };
                // 图片附件：输入框左侧图片按钮 / 粘贴图片 / 拖拽图片（后端统一压缩后再发给大模型）
                // 组件层上限设为硬上限 8，实际生效的张数上限（默认 4）由发送前校验 + 后端兜底
                el.images = {
                    files: { acceptedFormats: 'image/*', maxNumberOfFiles: MAX_IMAGE_FILES_HARD_LIMIT },
                    button: { position: 'inside-start', tooltip: true },
                };
                el.introMessage = {
                    text: '你好！我是媒体测试工具的 AI 助手，可以帮你写提示词、分析生成结果或解答问题。点击输入框左侧的图片按钮、粘贴或拖入图片即可发送图片（会先压缩再发给模型）。',
                };
                el.textInput = {
                    placeholder: { text: '输入消息，Enter 发送，Shift+Enter 换行；可粘贴或拖入图片…', style: { color: '#64748b' } },
                    styles: {
                        text: { color: '#f1f5f9' },
                        container: {
                            backgroundColor: 'rgba(0,0,0,0.25)',
                            border: '1px solid rgba(255,255,255,0.1)',
                            borderRadius: '10px',
                            color: '#f1f5f9',
                        },
                        focus: {
                            border: '1px solid #6366f1',
                            boxShadow: '0 0 0 2px rgba(99,102,241,0.2)',
                            backgroundColor: 'rgba(0,0,0,0.35)',
                        },
                    },
                };
                el.messageStyles = {
                    default: {
                        shared: {
                            bubble: {
                                color: '#e2e8f0',
                                backgroundColor: 'rgba(255,255,255,0.065)',
                                borderRadius: '12px',
                                fontSize: '13px',
                                lineHeight: '1.6',
                                padding: '9px 12px',
                            },
                        },
                        user: { bubble: { backgroundColor: '#4f46e5', color: '#ffffff' } },
                        ai: { bubble: { backgroundColor: 'rgba(255,255,255,0.065)', color: '#e2e8f0' } },
                    },
                };
                el.auxiliaryStyle = DEEP_CHAT_AUXILIARY_STYLE;
                el.remarkable = { breaks: true, linkTarget: '_blank' };
            };

            let deepChatConfigured = false;
            let copyRoot = null;
            let disposeCopyBlocks = null;
            let chatDisposed = false;
            const initDeepChat = async () => {
                if (!chatEl.value) return;
                if (!window.customElements.get('deep-chat')) {
                    try {
                        await window.customElements.whenDefined('deep-chat');
                    } catch (error) {
                        console.error('deep-chat 组件加载失败', error);
                        return;
                    }
                }
                const el = chatEl.value;
                if (!el) return;
                // 只配置一次：重复设置 connect / chatStyle 等属性会让 deep-chat 重置内部视图
                if (!deepChatConfigured) {
                    configureDeepChat(el);
                    deepChatConfigured = true;
                }
                await waitForChatRender();
                syncGalleryCards();
                if (!chatDisposed && el.shadowRoot && copyRoot !== el.shadowRoot) {
                    if (disposeCopyBlocks) disposeCopyBlocks();
                    copyRoot = el.shadowRoot;
                    // Deep Chat has no local File to submit for a gallery-only message.
                    const sendReference = event => {
                        if (!galleryRefs.value.length || streaming.value || countPendingAttachments()) return;
                        if (event.type === 'click' && !event.target.closest('.submit-button, #submit-button')) return;
                        if (event.type === 'keydown' && (event.key !== 'Enter' || event.shiftKey || event.isComposing || !event.target.isContentEditable)) return;
                        const input = el.shadowRoot.querySelector('[contenteditable="true"]');
                        if (!input || (input.textContent.trim() && !input.classList.contains('input-placeholder'))) return;
                        event.preventDefault();
                        event.stopPropagation();
                        el.submitUserMessage({text:'请查看这些图片'});
                    };
                    copyRoot.addEventListener('click', sendReference, true);
                    copyRoot.addEventListener('keydown', sendReference, true);
                    disposeCopyBlocks = window.MediaTesterCopyBlocks.install(copyRoot);
                }
            };

            // ------------------------------------------------------------------ panel actions
            const expand = async () => {
                open.value = true;
                storageSet(STORAGE.open, '1');
                await nextTick();
                await initDeepChat();
                // 收起期间 deep-chat 的可见消息仍在，但用数据库里的最新记录重绘一次，
                // 保证收起期间完成/停止/出错的回复、删除会话等状态一致
                if (loadedMessages.value.length) {
                    await renderMessages(loadedMessages.value);
                }
                await scrollChatToBottom();
                // 收起期间可能已有新消息落库（刷新最新的会话标题等元信息）
                refreshLoadedMessages();
            };

            const scrollChatToBottom = async () => {
                await new Promise(resolve => setTimeout(resolve, 60));
                if (chatEl.value && typeof chatEl.value.scrollToBottom === 'function') {
                    try { chatEl.value.scrollToBottom(); } catch (error) { /* ignore */ }
                }
            };

            const collapse = () => {
                open.value = false;
                storageSet(STORAGE.open, '0');
            };

            const togglePanel = async (name) => {
                if (panel.value === name) {
                    panel.value = '';
                    return;
                }
                panel.value = name;
                panelTab.value = name === 'memory' ? 'memory' : panelTab.value;
                if (name === 'history') await loadConversations();
                if (name === 'memory') {
                    await Promise.all([loadMemories(), loadSettings()]);
                }
            };

            const closePanel = () => { panel.value = ''; };

            const openSystemConfig = () => {
                window.dispatchEvent(new CustomEvent('mt:open-system-config'));
            };

            watch(selectedModel, (value) => {
                storageSet(STORAGE.model, value || '');
            });

            const onConfigSaved = () => { loadModels(); };
            const onKeydown = (event) => {
                if (event.key === 'Escape' && panel.value) closePanel();
            };
            // 拖拽在面板外取消 / 结束时，兜底隐藏放置提示
            const onWindowDragEnd = () => { dragActive.value = false; };

            onMounted(async () => {
                window.addEventListener('mt:config-saved', onConfigSaved);
                window.addEventListener('keydown', onKeydown);
                window.addEventListener('dragend', onWindowDragEnd);
                await nextTick();
                initDeepChat();
                loadModels();
                loadSettings();
                loadConversations();
                if (currentId.value) {
                    openConversation(currentId.value);
                }
            });

            onBeforeUnmount(() => {
                chatDisposed = true;
                if (disposeCopyBlocks) disposeCopyBlocks();
                window.removeEventListener('mt:config-saved', onConfigSaved);
                window.removeEventListener('keydown', onKeydown);
                window.removeEventListener('dragend', onWindowDragEnd);
                if (attachNoticeTimer) {
                    clearTimeout(attachNoticeTimer);
                    attachNoticeTimer = null;
                }
                if (currentAbort) {
                    try { currentAbort.abort(); } catch (error) { /* ignore */ }
                }
            });

            return {
                open, panel, panelTab, panelTabSet: (value) => { panelTab.value = value; },
                providers, modelsLoaded, modelsLoading, modelsError,
                selectedModel, modelOptions, hasModels, modelErrors, currentTitle,
                conversations, currentId, currentConversation,
                tray, mode, api,
                streaming, statusText, footerInfo, chatEl,
                panelRoot, dragActive, attachNotice,
                onPanelDragEnter, onPanelDragOver, onPanelDragLeave, onPanelDrop,
                memories, newMemory, settingsForm, settingsLoaded, settingsSaving, settingsMessage,
                formatTokens,
                expand, collapse, togglePanel, closePanel, openSystemConfig, attachGalleryImage,
                newConversation, openConversation, renameConversation, removeConversation, loadConversations,
                addMemory, toggleMemory, deleteMemory, saveSettings,
                loadModels,
            };
        },
        template: `
            <aside ref="panelRoot"
                   class="glass-panel relative z-20 flex shrink-0 flex-col overflow-hidden border-y-0 border-r-0 shadow-[4px_0_24px_rgba(0,0,0,0.2)] transition-all duration-200"
                   :class="open ? 'w-[400px] xl:w-[430px] max-[1180px]:fixed max-[1180px]:bottom-0 max-[1180px]:right-0 max-[1180px]:top-14 max-[1180px]:z-30 max-[1180px]:shadow-[-20px_0_60px_rgba(0,0,0,0.45)]' : 'w-11'"
                   @dragenter="onPanelDragEnter" @dragover="onPanelDragOver" @dragleave="onPanelDragLeave" @drop="onPanelDrop">
                <button v-show="!mobile && !open" type="button" @click="expand"
                        class="flex h-full w-full flex-col items-center gap-3 py-4 text-indigo-300 transition hover:bg-white/5 hover:text-indigo-100"
                        title="展开 AI 对话">
                    <svg class="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" d="M8 10h8M8 14h5m-8 6l2.4-2.4A2 2 0 018.1 17H19a2 2 0 002-2V6a2 2 0 00-2-2H5a2 2 0 00-2 2v9a2 2 0 002 2h1.1"></path></svg>
                    <span class="text-[11px] font-semibold tracking-[0.3em]" style="writing-mode: vertical-rl;">AI 对话</span>
                    <span v-if="streaming" class="h-2 w-2 animate-pulse rounded-full bg-indigo-400"></span>
                </button>

                <div v-show="mobile || open" class="flex min-h-0 flex-1 flex-col">
                    <header class="flex items-center gap-1.5 border-b border-white/5 px-2.5 py-2">
                        <select v-model="selectedModel" class="glass-input min-w-0 flex-1 appearance-none !py-1.5 text-xs" :title="'选择模型'">
                            <option v-if="!modelOptions.length" value="">{{ modelsLoading ? '正在读取模型…' : '未配置模型' }}</option>
                            <option v-for="item in modelOptions" :key="item.value" :value="item.value" class="bg-gray-900">{{ item.label }}</option>
                        </select>
                        <button type="button" class="chat-icon-btn" title="新对话" @click="newConversation">＋</button>
                        <button type="button" class="chat-icon-btn" :class="panel === 'history' ? 'chat-icon-btn-active' : ''" title="历史会话" @click="togglePanel('history')">
                            <svg class="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" d="M4 6h16M4 12h16M4 18h10"></path></svg>
                        </button>
                        <button type="button" class="chat-icon-btn" :class="panel === 'memory' ? 'chat-icon-btn-active' : ''" title="记忆与设置" @click="togglePanel('memory')">
                            <svg class="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z"></path></svg>
                        </button>
                        <button v-if="!mobile" type="button" class="chat-icon-btn" title="收起" @click="collapse">
                            <svg class="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5l7 7-7 7"></path></svg>
                        </button>
                    </header>

                    <creation-tray ref="tray" :cid="currentId" :api="api" :prefs="prefs" v-model="mode" :streaming="streaming"
                        @submitted="$emit('submitted')"></creation-tray>
                    <div class="relative min-h-0 flex-1">
                        <deep-chat ref="chatEl" class="block h-full w-full"></deep-chat>

                        <div v-if="modelsLoaded && !hasModels" class="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-slate-950/85 p-5 text-center">
                            <p class="text-sm font-medium text-gray-200">尚未配置对话模型</p>
                            <p class="text-xs leading-relaxed text-gray-400">请在右上角“系统配置”中填写 DeepSeek 或 GPT 的 Base URL 与 API Key，保存后即可开始对话。</p>
                            <p v-if="modelsError" class="text-[11px] text-red-300">{{ modelsError }}</p>
                            <button type="button" class="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500" @click="openSystemConfig">打开系统配置</button>
                        </div>
                        <div v-else-if="modelErrors.length" class="pointer-events-none absolute inset-x-2 top-2 rounded-lg border border-amber-300/20 bg-amber-950/85 px-3 py-1.5 text-[11px] leading-relaxed text-amber-100">
                            {{ modelErrors.join('；') }}
                        </div>
                    </div>

                    <footer class="flex items-center justify-between gap-2 border-t border-white/5 px-3 py-1.5 text-[10px] text-gray-500">
                        <span class="min-w-0 flex-1 truncate" :title="statusText || currentTitle">{{ statusText || (streaming ? '生成中…' : currentTitle) }}</span>
                        <span v-if="footerInfo.contextUsed" class="shrink-0" :title="'上次请求输入 / 输出 tokens'">
                            上下文 {{ formatTokens(footerInfo.contextUsed) }} / {{ formatTokens(settingsForm.context_tokens) }}
                        </span>
                    </footer>

                    <!-- 历史会话 -->
                    <div v-if="panel === 'history'" class="absolute inset-0 z-20 flex flex-col bg-slate-950/95 backdrop-blur-xl">
                        <div class="flex items-center justify-between border-b border-white/5 px-3 py-2.5">
                            <span class="text-xs font-semibold text-gray-200">历史会话（{{ conversations.length }}）</span>
                            <div class="flex items-center gap-1">
                                <button type="button" class="chat-icon-btn" title="新对话" @click="newConversation">＋</button>
                                <button type="button" class="chat-icon-btn" title="关闭" @click="closePanel">×</button>
                            </div>
                        </div>
                        <div class="min-h-0 flex-1 space-y-1 overflow-y-auto p-2">
                            <div v-for="item in conversations" :key="item.id"
                                 class="flex items-center gap-1 rounded-lg border px-2 py-1.5 transition"
                                 :class="item.id === currentId ? 'border-indigo-400/30 bg-indigo-500/10' : 'border-transparent hover:bg-white/5'">
                                <button type="button" class="min-w-0 flex-1 text-left" @click="openConversation(item.id)">
                                    <p class="truncate text-xs text-gray-200">{{ item.title || '新对话' }}</p>
                                    <p class="mt-0.5 truncate text-[10px] text-gray-500">{{ item.model || '未设置模型' }} · {{ item.message_count || 0 }} 条 · {{ item.updated_at }}</p>
                                </button>
                                <button type="button" class="chat-mini-btn" title="重命名" @click="renameConversation(item)">改</button>
                                <button type="button" class="chat-mini-btn hover:!text-red-300" title="删除" @click="removeConversation(item)">删</button>
                            </div>
                            <p v-if="!conversations.length" class="px-2 py-6 text-center text-xs text-gray-500">暂无历史会话</p>
                        </div>
                    </div>

                    <!-- 记忆与设置 -->
                    <div v-if="panel === 'memory'" class="absolute inset-0 z-20 flex flex-col bg-slate-950/95 backdrop-blur-xl">
                        <div class="flex items-center justify-between border-b border-white/5 px-3 py-2">
                            <div class="flex gap-1 rounded-lg border border-white/10 bg-white/5 p-0.5 text-[11px]">
                                <button type="button" class="rounded-md px-2 py-1 transition" :class="panelTab === 'memory' ? 'bg-indigo-500/25 text-indigo-100' : 'text-gray-400 hover:text-gray-200'" @click="panelTab = 'memory'">长期记忆</button>
                                <button type="button" class="rounded-md px-2 py-1 transition" :class="panelTab === 'settings' ? 'bg-indigo-500/25 text-indigo-100' : 'text-gray-400 hover:text-gray-200'" @click="panelTab = 'settings'">对话设置</button>
                            </div>
                            <button type="button" class="chat-icon-btn" title="关闭" @click="closePanel">×</button>
                        </div>
                        <div v-if="panelTab === 'memory'" class="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
                            <p class="text-[11px] leading-relaxed text-gray-500">长期记忆会在每次对话时注入系统提示词，实现跨会话记忆；压缩较早对话时也会自动提炼新的记忆。</p>
                            <div class="flex gap-1.5">
                                <input v-model="newMemory" class="glass-input text-xs" placeholder="添加一条记忆，例如：用户偏好中文回答" @keydown.enter.prevent="addMemory">
                                <button type="button" class="shrink-0 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:opacity-40" :disabled="!newMemory.trim()" @click="addMemory">添加</button>
                            </div>
                            <div v-for="item in memories" :key="item.id" class="flex items-start gap-2 rounded-lg border border-white/10 bg-white/[0.03] px-2.5 py-2 text-xs" :class="item.enabled ? '' : 'opacity-50'">
                                <input type="checkbox" class="mt-0.5 h-3.5 w-3.5 accent-indigo-500" :checked="!!item.enabled" @change="toggleMemory(item)">
                                <p class="min-w-0 flex-1 break-words leading-relaxed text-gray-300">{{ item.content }}</p>
                                <button type="button" class="shrink-0 text-gray-500 transition hover:text-red-300" title="删除" @click="deleteMemory(item)">×</button>
                            </div>
                            <p v-if="!memories.length" class="py-5 text-center text-xs text-gray-500">还没有长期记忆</p>
                        </div>
                        <div v-else class="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
                            <div>
                                <label class="mb-1.5 block text-xs font-medium text-gray-400">系统提示词</label>
                                <textarea v-model="settingsForm.system_prompt" rows="4" class="glass-input resize-none text-xs"></textarea>
                            </div>
                            <label class="flex cursor-pointer items-center gap-2 text-xs text-gray-300">
                                <input type="checkbox" v-model="settingsForm.auto_summary" class="h-3.5 w-3.5 accent-indigo-500">
                                <span>长对话自动压缩较早消息为滚动摘要</span>
                            </label>
                            <label class="flex cursor-pointer items-center gap-2 text-xs text-gray-300">
                                <input type="checkbox" v-model="settingsForm.auto_memory" class="h-3.5 w-3.5 accent-indigo-500">
                                <span>压缩历史时自动提炼长期记忆</span>
                            </label>
                            <div>
                                <label class="mb-1.5 block text-xs font-medium text-gray-400">摘要 / 记忆提炼模型</label>
                                <select v-model="settingsForm.summary_model" class="glass-input appearance-none text-xs">
                                    <option value="" class="bg-gray-900">自动（优先已配置的其它模型）</option>
                                    <option v-for="item in modelOptions" :key="'summary-' + item.value" :value="item.value" class="bg-gray-900">{{ item.label }}</option>
                                </select>
                            </div>
                            <div>
                                <label class="mb-1.5 block text-xs font-medium text-gray-400">上下文预算：{{ settingsForm.context_tokens }} tokens</label>
                                <input type="range" min="8000" max="128000" step="4000" v-model.number="settingsForm.context_tokens" class="w-full accent-indigo-500">
                                <p class="mt-1 text-[10px] leading-relaxed text-gray-500">输入超过预算约 72% 时，会把较早消息连同旧摘要合并为新摘要；完整原始消息仍保留在数据库中。</p>
                            </div>
                            <div class="rounded-xl border border-white/10 bg-white/[0.02] p-2.5 space-y-2.5">
                                <p class="text-xs font-semibold text-gray-300">图片压缩（发送给大模型前在服务端处理）</p>
                                <div>
                                    <label class="mb-1 block text-[11px] text-gray-400">最长边：{{ settingsForm.image_max_side }} px · JPEG 质量：{{ settingsForm.image_quality }}</label>
                                    <div class="flex items-center gap-2">
                                        <input type="range" min="512" max="2048" step="64" v-model.number="settingsForm.image_max_side" class="w-full accent-indigo-500" title="压缩后图片最长边像素">
                                        <input type="range" min="60" max="95" step="5" v-model.number="settingsForm.image_quality" class="w-full accent-indigo-500" title="JPEG 质量">
                                    </div>
                                    <p class="mt-1 text-[10px] leading-relaxed text-gray-500">大图会等比缩放到最长边以内并重新编码为 JPEG（目标 ≤ 600 KB，超限自动降质量 / 继续缩小）。</p>
                                </div>
                                <div class="grid grid-cols-2 gap-2">
                                    <div>
                                        <label class="mb-1 block text-[11px] text-gray-400">每条消息最多图片数：{{ settingsForm.image_max_count }}</label>
                                        <input type="range" min="1" max="8" step="1" v-model.number="settingsForm.image_max_count" class="w-full accent-indigo-500">
                                    </div>
                                    <div>
                                        <label class="mb-1 block text-[11px] text-gray-400">每次回发历史图片数：{{ settingsForm.image_history_count }}</label>
                                        <input type="range" min="0" max="20" step="1" v-model.number="settingsForm.image_history_count" class="w-full accent-indigo-500">
                                    </div>
                                </div>
                                <p class="text-[10px] leading-relaxed text-gray-500">仅最近 N 张历史图片会随请求重新发给模型（合计 ≤ 4 MB），更早的图片在上下文中用“[图片]”占位，但会话记录和图片文件仍保留。</p>
                            </div>
                            <div class="flex items-center gap-2">
                                <button type="button" class="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:opacity-40" :disabled="settingsSaving" @click="saveSettings">{{ settingsSaving ? '保存中…' : '保存设置' }}</button>
                                <span v-if="settingsMessage" class="text-[11px] text-gray-400">{{ settingsMessage }}</span>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- 拖拽图片到对话时的放置提示 -->
                <div v-if="dragActive" class="pointer-events-none absolute inset-2 z-40 flex flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-indigo-400/80 bg-indigo-950/85 px-6 text-center shadow-[inset_0_0_60px_rgba(79,70,229,0.25)] backdrop-blur-sm">
                    <svg class="h-8 w-8 text-indigo-300" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.6" d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z"></path></svg>
                    <p class="text-sm font-semibold text-indigo-50">松开鼠标，把图片加入对话</p>
                    <p class="text-[11px] leading-relaxed text-indigo-200/80">图片会显示在输入框上方，可继续输入文字后一起发送</p>
                </div>

                <!-- 图片读取 / 错误提示 -->
                <div v-if="(mobile || open) && attachNotice" class="pointer-events-none absolute inset-x-4 bottom-24 z-40 flex justify-center">
                    <div class="max-w-full truncate rounded-lg border border-amber-300/25 bg-amber-950/90 px-3 py-1.5 text-[11px] text-amber-100 shadow-xl backdrop-blur-md">
                        {{ attachNotice }}
                    </div>
                </div>
            </aside>
        `,
    };
})();
