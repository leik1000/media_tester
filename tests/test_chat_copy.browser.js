// Run this function in a browser after loading web/chat-copy.js.
async () => {
    const passed = [];
    const assert = (condition, message) => { if (!condition) throw new Error(message); };
    const settle = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = host.attachShadow({ mode: 'open' });
    const originalClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
    const originalExecCommand = document.execCommand;
    let copied = null;
    let dispose;
    try {
        Object.defineProperty(navigator, 'clipboard', {
            configurable: true, value: { writeText: async text => { copied = text; } },
        });
        root.innerHTML = '<div class="ai-message-text"><p>视频提示词说明</p><pre><code>镜头缓慢推进\n微风吹动衣角 &amp; 光影</code></pre><p>建议时长 5 秒</p><pre><code>负向提示词正文</code></pre></div><div class="user-message-text"><pre><code>用户内容</code></pre></div>';
        dispose = window.MediaTesterCopyBlocks.install(root);
        const buttons = () => root.querySelectorAll('.mt-copy-block');
        assert(buttons().length === 2, 'Each assistant block gets one button; user blocks get none');
        buttons()[0].click();
        await settle();
        assert(copied === '镜头缓慢推进\n微风吹动衣角 & 光影', 'Copy only decoded body text and preserve newlines');
        assert(buttons()[0].textContent === '已复制', 'Success feedback');
        buttons()[1].click();
        await settle();
        assert(copied === '负向提示词正文', 'Independent blocks copy separately');
        passed.push('history blocks / exact body / separate blocks / feedback');

        const pre = root.querySelector('pre');
        pre.innerHTML = '<code>流式更新后的内容</code>';
        await settle();
        assert(buttons().length === 2, 'Stream replacement restores one button');
        pre.querySelector('code').append('，最新文字');
        await settle();
        buttons()[0].click();
        await settle();
        assert(copied === '流式更新后的内容，最新文字', 'Copy reads the latest stream text');
        assert(buttons().length === 2, 'Observer does not duplicate buttons');
        passed.push('stream replacement / current text / no duplicates');

        Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined });
        document.execCommand = command => {
            assert(command === 'copy', 'Fallback command');
            copied = document.querySelector('textarea').value;
            return true;
        };
        buttons()[1].click();
        await settle();
        assert(copied === '负向提示词正文', 'HTTP clipboard fallback copies only body');
        assert(!document.querySelector('textarea'), 'Fallback removes temporary input');
        passed.push('clipboard fallback / cleanup');

        document.execCommand = () => false;
        buttons()[0].click();
        await settle();
        assert(buttons()[0].textContent === '复制失败，请重试', 'Failure must not claim success');
        passed.push('failure feedback');

        dispose();
        assert(buttons().length === 0, 'Dispose removes controls');
        root.querySelector('pre').innerHTML = '<code>新内容</code>';
        await settle();
        assert(buttons().length === 0, 'Disposed observer stays disconnected');
        dispose = window.MediaTesterCopyBlocks.install(root);
        assert(buttons().length === 2, 'Reopening can install cleanly');
        passed.push('dispose / reinstall');
        return { passed };
    } finally {
        if (dispose) dispose();
        host.remove();
        document.execCommand = originalExecCommand;
        if (originalClipboard) Object.defineProperty(navigator, 'clipboard', originalClipboard);
        else delete navigator.clipboard;
    }
};
