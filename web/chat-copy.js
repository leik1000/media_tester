/* Copy only the body of an assistant's Markdown block, including streamed/history blocks. */
(function () {
    const BUTTON_CLASS = 'mt-copy-block';

    const writeClipboard = async (text) => {
        if (navigator.clipboard && navigator.clipboard.writeText) {
            try {
                await navigator.clipboard.writeText(text);
                return;
            } catch (_) { /* Fall back for browsers that deny the Clipboard API. */ }
        }
        const focused = document.activeElement;
        const input = document.createElement('textarea');
        input.value = text;
        input.setAttribute('readonly', '');
        input.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0';
        document.body.appendChild(input);
        try {
            input.select();
            if (!document.execCommand('copy')) throw new Error('复制失败');
        } finally {
            input.remove();
            focused?.focus({ preventScroll: true });
        }
    };

    const install = (root) => {
        let stopped = false;
        let frame = null;
        const timers = new Map();
        const pending = new WeakSet();
        const decorate = () => {
            frame = null;
            if (stopped) return;
            root.querySelectorAll('.ai-message-text pre').forEach(pre => {
                if (!pre.querySelector('code') || pre.querySelector(`.${BUTTON_CLASS}`)) return;
                const button = document.createElement('button');
                button.type = 'button';
                button.className = BUTTON_CLASS;
                button.textContent = '复制';
                button.title = '只复制此内容块的正文';
                button.setAttribute('aria-label', '复制此内容块');
                button.setAttribute('aria-live', 'polite');
                pre.prepend(button);
            });
        };
        const observer = new MutationObserver(() => {
            if (frame === null && !stopped) frame = requestAnimationFrame(decorate);
        });
        const onClick = async (event) => {
            const button = event.target.closest?.(`button.${BUTTON_CLASS}`);
            if (!button || !root.contains(button)) return;
            const code = button.closest('.ai-message-text pre')?.querySelector('code');
            if (!code || pending.has(button)) return;
            event.preventDefault();
            event.stopPropagation();
            pending.add(button);
            if (timers.has(button)) clearTimeout(timers.get(button));
            try {
                // Read at click time: the stream may have replaced/extended the block.
                await writeClipboard(code.textContent || '');
                if (!stopped) button.textContent = '已复制';
            } catch (_) {
                if (!stopped) button.textContent = '复制失败，请重试';
            } finally {
                pending.delete(button);
                if (!stopped) {
                    timers.set(button, setTimeout(() => {
                        if (button.isConnected) button.textContent = '复制';
                        timers.delete(button);
                    }, 1800));
                }
            }
        };
        decorate();
        observer.observe(root, { childList: true, subtree: true, characterData: true });
        root.addEventListener('click', onClick);
        return () => {
            stopped = true;
            observer.disconnect();
            if (frame !== null) cancelAnimationFrame(frame);
            timers.forEach(clearTimeout);
            timers.clear();
            root.removeEventListener('click', onClick);
            root.querySelectorAll(`button.${BUTTON_CLASS}`).forEach(button => button.remove());
        };
    };

    window.MediaTesterCopyBlocks = { install };
})();
