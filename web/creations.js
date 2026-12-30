// Persistent conversation cards live outside Deep Chat's replaceable message DOM.
window.CreationTray = {
    props: ['cid', 'api', 'prefs', 'modelValue', 'streaming'],
    emits: ['update:modelValue', 'submitted', 'preview'],
    setup(props, { emit, expose }) {
        const { ref, computed, watch, onBeforeUnmount } = Vue;
        const cards = ref([]), assets = ref({}), models = ref({image: [], video: []});
        const selected = ref(''), panel = ref(''), busy = ref(false), error = ref('');
        const card = computed(() => cards.value.find(c => c.id === selected.value) || cards.value.at(-1));
        const batch = computed(() => cards.value.filter(c => c.batch === card.value?.batch && c.status === 'draft'));
        const labels = {draft:'待确认', starting:'提交中', pending:'排队中', running:'生成中', completed:'已完成', error:'失败', failed:'失败'};
        const running = c => ['starting','pending','running'].includes(c.status);
        const path = id => `/api/chat/conversations/${encodeURIComponent(id)}/creations`;
        let timer, serial = 0;
        async function refresh(id = props.cid) {
            if (!id || id !== props.cid) return;
            const seq = ++serial;
            clearTimeout(timer);
            try {
                const data = await props.api(path(id));
                if (seq !== serial || id !== props.cid) return;
                for (const c of data.cards) {
                    const old = cards.value.find(o => o.id === c.id);
                    if (old?.status === 'draft' && c.status === 'draft') c.params = old.params;
                    if (old && running(old) && !running(c)) emit('submitted');
                }
                cards.value = data.cards;
                assets.value = data.assets;
                models.value = data.models;
            } catch (e) {
                if (seq === serial) error.value = e.message;
            } finally {
                if (seq === serial && cards.value.some(running)) timer = setTimeout(() => refresh(id), 4500);
            }
        }
        watch(() => props.cid, id => {
            ++serial;
            clearTimeout(timer);
            selected.value = panel.value = error.value = '';
            cards.value = []; assets.value = {};
            refresh(id);
        }, { immediate: true });
        onBeforeUnmount(() => { ++serial; clearTimeout(timer); });
        async function act(action, uid = card.value?.id, id = props.cid) {
            if (!uid || !id || busy.value) return;
            const c = cards.value.find(x => x.id === uid);
            busy.value = true; error.value = '';
            try {
                let url = path(id) + '/' + uid, body = {};
                if (action === 'end') url = `/api/task/${c.taskId}/end-tracking`;
                if (action === 'confirm') body.params = c.params;
                if (action === 'copy' || action === 'video') {
                    url += '/copy'; body.video = action === 'video';
                }
                const result = await props.api(url, { method: 'POST', body: JSON.stringify(body) });
                if (result.id && props.cid === id) selected.value = result.id;
                if (!result.id) emit('submitted');
            } catch (e) {
                if (props.cid === id) error.value = e.message;
            } finally {
                await refresh(id);
                busy.value = false;
            }
        }
        let queue = Promise.resolve();
        function enqueue(id, items) {
            queue = queue.then(async () => {
                for (const item of items) {
                    try {
                        await props.api(path(id) + '/' + item.id, {method:'POST', body:JSON.stringify({params:item.params})});
                        emit('submitted');
                    } catch (e) {
                        if (props.cid === id) error.value = (item.label || '提交失败') + '：' + e.message;
                    }
                }
                await refresh(id);
            });
            return queue;
        }
        async function confirmBatch() {
            if (busy.value || !batch.value.length) return;
            busy.value = true; error.value = '';
            try { await enqueue(props.cid, JSON.parse(JSON.stringify(batch.value))); }
            finally { busy.value = false; }
        }
        expose({receive(id, event) {
            if (props.cid === id) {
                selected.value = event.id; panel.value = 'cards'; error.value = '';
            }
            if (event.auto && props.modelValue === 'auto') enqueue(id, [{id:event.id}]);
            else refresh(id);
        }});
        const toggle = name => {
            panel.value = panel.value === name ? '' : name;
            if (panel.value) refresh();
        };
        const catalog = computed(() => ({image: Object.keys(IMAGE_MODEL_CAPS), video: Object.keys(VIDEO_MODEL_CAPS)
            .filter(k => VIDEO_MODEL_CAPS[k].variants.some(v => v.required.every(r => ['startFrame','endFrame','ref'].includes(r))))}));
        const fields = computed(() => {
            if (!card.value) return {};
            const p = card.value.params;
            if (card.value.kind === 'image') {
                const cap = IMAGE_MODEL_CAPS[p.model];
                return {aspect_ratio: cap?.ratios, image_size: cap?.sizes, quality: cap?.supportsQuality ? cap.qualities || IMAGE_QUALITY_OPTIONS : []};
            }
            const cap = VIDEO_MODEL_CAPS[p.model];
            const roles = !p.references.length ? [] : p.frames ? ['startFrame','endFrame'].slice(0,p.references.length) : ['ref'];
            const v = cap?.variants.filter(v => v.required.every(r=>roles.includes(r)) && roles.every(r=>v.roles.includes(r)))
                .sort((a,b)=>a.roles.length-b.roles.length)[0];
            return {aspect_ratio:v?.paramOptions.ratio ?? cap?.ratios, duration:v?.paramOptions.duration ?? cap?.durations,
                resolution:v?.paramOptions.resolution ?? cap?.resolutions};
        });
        const reset = () => {
            for (const key of ['aspect_ratio','duration','resolution','quality','image_size']) delete card.value.params[key];
        };
        const reference = label => {
            const p = card.value.params;
            const list = p.references;
            if (list.includes(label)) list.splice(list.indexOf(label), 1); else list.push(label);
            if (card.value.kind === 'video') { p.frames = list.length > 0 && list.length <= 2; reset(); }
        };
        return {card, cards, batch, confirmBatch, assets, labels, selected, panel, busy, error, models, catalog, fields, running, toggle, act, reset, reference,
            names:{aspect_ratio:'比例', duration:'时长（秒）', resolution:'分辨率', quality:'质量', image_size:'尺寸'}};
    },
    template: `
    <section class="creation-tray">
        <div class="ct-bar">
            <select aria-label="创作模式" :value="modelValue" :disabled="streaming || busy" @change="$emit('update:modelValue',$event.target.value)">
                <option value="off">仅对话</option><option value="confirm">确认生成</option><option value="auto">自动生成</option>
            </select>
            <button @click="toggle('cards')" :aria-expanded="panel==='cards'">作品 {{cards.length || ''}} <span v-if="card">· {{labels[card.status]}}</span></button>
            <button @click="toggle('prefs')" :aria-expanded="panel==='prefs'">设置</button>
        </div>
        <p v-if="error" role="alert" @click="error=''">{{error}}</p>
        <div v-if="panel==='prefs'" class="ct-box">
            <strong>创作默认值</strong>
            <div class="ct-fields"><label v-for="k in ['image','video']" style="display:flex;align-items:center;min-height:36px"><input type="checkbox" v-model="prefs[k+'_enabled']">启用{{k==='image'?'图片':'视频'}}生成</label></div>
            <label v-for="kind in ['image','video']">{{kind==='image'?'图片':'视频'}}模型
                <select v-model="prefs[kind]"><option value="">{{kind==='image'?'默认 · gpt-image-2.6-sunburst':'跟随生成页或可用模型'}}</option><option v-for="m in catalog[kind]" :value="m">{{m}}</option></select>
            </label>
            <div class="ct-fields">
                <label>图片尺寸<select v-model="prefs.image_size"><option v-for="s in ['1K','2K','4K']">{{s}}</option></select></label>
                <label>图片比例<select v-model="prefs.aspect_ratio"><option value="subject">按题材自动</option><option v-for="s in ['1:1','16:9','9:16','4:3','3:4','3:2','2:3','4:5','21:9']">{{s}}</option></select></label>
                <label>视频秒数<input type="number" min="1" max="45" v-model.number="prefs.duration"></label>
                <label>提示词<select v-model="prefs.optimize"><option value="original">原文</option><option value="smart">智能优化</option><option value="pro">专业优化</option></select></label>
            </div>
            <small v-if="prefs.aspect_ratio==='subject'">人像默认 9:16，风景、海报等默认 16:9。对话中指定的比例优先。</small>
            <small>仅可使用已配置密钥的模型。自动生成会直接提交，每条消息最多 10 项。</small>
        </div>
        <div v-if="panel==='cards'" class="ct-box">
            <p v-if="!card">试试「生成一张 9:16 的城市夜景图」</p>
            <select v-if="cards.length" aria-label="本次对话的作品" :value="card.id" @change="selected=$event.target.value;error=''">
                <option v-for="c in [...cards].reverse()" :value="c.id">{{c.label}} · {{labels[c.status]}} · {{c.params.model}}</option>
            </select>
            <button v-if="batch.length > 1 && modelValue !== 'off'" :disabled="busy || streaming" @click="confirmBatch">确认本批全部生成（{{batch.length}} 项）</button>
            <template v-if="card?.status==='draft'">
                <textarea rows="3" aria-label="生成提示词" placeholder="描述你想要的画面或运镜" v-model="card.params.prompt"></textarea>
                <select aria-label="生成模型" v-model="card.params.model" @change="reset"><option v-for="m in models[card.kind]" :value="m">{{m}}</option></select>
                <div class="ct-fields">
                    <template v-for="(values,key) in fields"><label v-if="values?.length">{{names[key]}}
                        <select v-model="card.params[key]"><option :value="undefined">默认</option><option v-for="v in values" :value="v">{{v}}</option></select>
                    </label></template>
                </div>
                <label v-if="card.kind==='video' && card.params.references.length"><select v-model="card.params.frames" @change="reset"><option :value="true">首帧 / 首尾帧（按顺序）</option><option :value="false">普通参考图</option></select></label>
            </template>
            <template v-if="!card || card.status==='draft'">
                <small v-if="Object.keys(assets).length">{{card ? '点选参考图：'+(card.params.references.join(' → ') || '未选') : '可在对话中引用以下编号'}}</small>
                <div v-if="Object.keys(assets).length" class="ct-assets"><button v-for="(url,label) in assets" :aria-pressed="card?.params.references.includes(label)" @click="card && reference(label)"><img loading="lazy" :src="url">{{label}}</button></div>
            </template>
            <button v-if="card?.status==='draft'" class="ct-primary" :disabled="busy || modelValue==='off' || !card.params.prompt.trim()" @click="act('confirm')">{{busy?'提交中…':modelValue==='off'?'请切换创作模式':'确认生成'}}</button>
            <template v-else-if="card">
                <img v-if="card.url && card.kind==='image'" class="ct-result" :src="card.thumbnail || card.url" alt="查看原图" @click="$emit('preview',card)">
                <video v-if="card.url && card.kind==='video'" controls playsinline preload="none" class="ct-result" :poster="card.thumbnail" :src="card.url"></video>
                <p v-if="card.error" role="alert">{{card.error}}</p>
                <details><summary>{{card.label}} · {{labels[card.status]}} · 提示词和参数</summary>{{card.params.prompt}}<br>{{[card.params.model,card.params.aspect_ratio,card.params.image_size,card.params.quality,card.params.resolution,card.params.duration && card.params.duration+'s',...card.params.references].filter(Boolean).join(' · ')}}</details>
                <div class="ct-bar">
                    <button v-if="running(card)" :disabled="busy || card.status==='starting'" @click="act('end')">结束跟踪</button>
                    <button v-else :disabled="busy" @click="act('copy')">重新生成</button>
                    <button v-if="card.url && card.kind==='image'" :disabled="busy" @click="act('video')">做视频</button>
                    <a v-if="card.url" :href="'/api/task/'+card.taskId+'/download'">下载</a>
                    <button @click="panel=''">收起</button>
                </div>
            </template>
        </div>
    </section>`
};
