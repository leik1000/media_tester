const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function boot(savedFilter) {
    let state;
    let respond = async () => ({ tasks: [], total: 0, page: 1, total_pages: 1 });
    const storage = new Map(savedFilter ? [['media-tester.gallery-filter', savedFilter]] : []);
    const intervals = new Map();
    let intervalId = 0;
    const requests = [];
    const fetch = async (url) => {
        requests.push(url);
        const data = await respond(url);
        return { ok: true, status: 200, json: async () => data };
    };
    const app = { component() {}, mount() {}, config: { compilerOptions: {} } };
    const context = {
        Vue: {
            createApp(options) { state = options.setup(); return app; },
            ref: value => ({ value }), reactive: value => value,
            computed: getter => ({ get value() { return getter(); } }),
            watch() {}, onMounted() {}, onBeforeUnmount() {},
        },
        window: { fetch, location: { pathname: '/' }, addEventListener() {} },
        document: { querySelector: () => null },
        localStorage: { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value) },
        fetch, URLSearchParams, console, FormData,
        setInterval(callback) { const id = ++intervalId; intervals.set(id, callback); return id; },
        clearInterval: id => intervals.delete(id),
        setTimeout() {}, clearTimeout() {},
    };
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8'), context);
    return { state, storage, intervals, requests, respond: fn => { respond = fn; } };
}

test('defaults to assets and remembers valid filter preferences', async () => {
    const harness = boot();
    assert.equal(harness.state.galleryFilter.value, 'assets');
    await harness.state.setGalleryFilter('errors');
    assert.equal(harness.storage.get('media-tester.gallery-filter'), 'errors');
    assert.match(harness.requests.at(-1), /filter=errors/);
    assert.equal(boot('video').state.galleryFilter.value, 'video');
    assert.equal(boot('invalid').state.galleryFilter.value, 'assets');
});

test('shortest column receives next image, appending keeps loaded cards and ignores overlaps', async () => {
    const h = boot();
    h.state.mobile.value = true;
    const cards = [2, 0.5, 1, 1, 1].map((ratio, i) => ({ id: String(i), type: 'image', status: 'completed',
        url: '/a.png', thumbnailWidth: 200, thumbnailHeight: 200 * ratio }));
    h.respond(async url => ({ tasks: url.includes('page=2') ? cards.slice(3) : cards.slice(0, 4),
        page: url.includes('page=2') ? 2 : 1, total: 5, total_pages: 2 }));
    await h.state.refreshTaskList();
    const layout = h.state.waterfall.value.cards;
    assert.equal(layout[3].style.left, layout[1].style.left);
    assert.equal(layout[3].top, layout[1].bottom + 5);
    await h.state.nextPage();
    assert.equal(h.state.waterfall.value.cards.length, 5);
    assert.equal(h.state.waterfall.value.cards[3].top, layout[3].top);
    await h.state.setGalleryFilter('video');
    assert.equal(h.state.waterfall.value.cards.length, 0);
});

test('a late response cannot overwrite a newer filter', async () => {
    const harness = boot();
    let resolveOld;
    harness.respond(url => url.includes('filter=image')
        ? new Promise(resolve => { resolveOld = resolve; })
        : Promise.resolve({ tasks: [{ id: 'video', type: 'video', status: 'completed', url: '/video.mp4' }], total: 1, page: 1, total_pages: 1 }));
    const old = harness.state.setGalleryFilter('image');
    await harness.state.setGalleryFilter('video');
    resolveOld({ tasks: [{ id: 'image' }], total: 99, page: 3, total_pages: 5 });
    await old;
    assert.equal(harness.state.results.value[0].id, 'video');
    assert.equal(harness.state.totalItems.value, 1);
    assert.equal(harness.state.currentPage.value, 1);
    assert.equal(harness.state.galleryLoading.value, false);
});

for (const status of ['completed', 'failed', 'error']) {
    test(`running preview stays visible across filters and refreshes after ${status}`, async () => {
        const harness = boot();
        let terminal = false;
        harness.respond(async url => {
            if (url.startsWith('/api/task/')) {
                terminal = true;
                return { status, media_url: '/done.mp4', logs: ['done'] };
            }
            return {
                tasks: terminal && status === 'completed'
                    ? [{ id: 'task', type: 'video', status, url: '/done.mp4' }] : [],
                active_tasks: terminal ? [] : [{ id: 'task', type: 'video', status: 'running' }],
                total: terminal && status === 'completed' ? 1 : 0, page: 1, total_pages: 1,
            };
        });
        await harness.state.refreshTaskList();
        assert.equal(harness.state.paginatedResults.value.length, 1);
        assert.equal(harness.state.isLoading.value, true);
        for (const filter of ['all', 'assets', 'image', 'video', 'errors']) {
            await harness.state.setGalleryFilter(filter);
            assert.equal(harness.state.paginatedResults.value.length, 1);
            assert.equal(harness.state.paginatedResults.value[0].id, 'task');
        }
        await harness.state.setGalleryFilter('assets');
        assert.equal(harness.intervals.size, 1);
        await [...harness.intervals.values()][0]();
        assert.equal(harness.intervals.size, 0);
        assert.equal(harness.state.isLoading.value, false);
        assert.equal(harness.state.paginatedResults.value.length, status === 'completed' ? 1 : 0);
        assert.equal(harness.state.galleryFilter.value, 'assets');
    });
}

test('active previews are pinned once and survive pagination and list loading', async () => {
    const harness = boot();
    harness.respond(async () => ({
        tasks: [
            { id: 'finished', type: 'image', status: 'completed', url: '/image.png' },
            { id: 'active', type: 'video', status: 'running' },
        ],
        active_tasks: [{ id: 'active', type: 'video', status: 'running' }],
        page: 2, total: 30, total_pages: 2,
    }));
    await harness.state.setGalleryFilter('all');
    assert.equal(harness.state.currentPage.value, 2);
    assert.equal(harness.state.paginatedResults.value.map(item => item.id).join(','), 'active,finished');
    let resolve;
    harness.respond(() => new Promise(done => { resolve = done; }));
    const loading = harness.state.setGalleryFilter('errors');
    assert.equal(harness.state.paginatedResults.value.map(item => item.id).join(','), 'active');
    resolve({ tasks: [], active_tasks: [{ id: 'active', type: 'video', status: 'running' }], total: 0, page: 1, total_pages: 1 });
    await loading;
    assert.equal(harness.state.paginatedResults.value.length, 1);
});

test('manual end removes the preview and ignores an in-flight running response', async () => {
    const harness = boot();
    let ended = false;
    let resolvePoll;
    harness.respond(async url => {
        if (url.endsWith('/end-tracking')) {
            ended = true;
            return { changed: true, task: { id: 'task', taskId: 'task', type: 'video', status: 'error', error: 'manual' } };
        }
        if (url.startsWith('/api/task/')) return new Promise(resolve => { resolvePoll = resolve; });
        return { tasks: [], active_tasks: ended ? [] : [{ id: 'task', type: 'video', status: 'running' }], total: 0, page: 1, total_pages: 1 };
    });
    await harness.state.refreshTaskList();
    const poll = [...harness.intervals.values()][0]();
    const item = harness.state.paginatedResults.value[0];
    await harness.state.endTaskTracking(item);
    assert.equal(harness.intervals.size, 0);
    assert.equal(harness.state.paginatedResults.value.length, 0);
    resolvePoll({ status: 'running' });
    await poll;
    assert.equal(harness.state.paginatedResults.value.length, 0);
    assert.equal(harness.state.isLoading.value, false);
    assert.equal(harness.state.endingTasks.size, 0);
});

test('a failed end request keeps the active preview and permits retry', async () => {
    const harness = boot();
    harness.respond(async url => {
        if (url.endsWith('/end-tracking')) throw new Error('network unavailable');
        return { tasks: [], active_tasks: [{ id: 'task', type: 'image', status: 'running' }], total: 0, page: 1, total_pages: 1 };
    });
    await harness.state.refreshTaskList();
    await harness.state.endTaskTracking(harness.state.paginatedResults.value[0]);
    assert.equal(harness.state.paginatedResults.value.length, 1);
    assert.equal(harness.intervals.size, 1);
    assert.equal(harness.state.endingTasks.size, 0);
    assert.match(harness.state.taskActionError.value, /network unavailable/);
});
