/* ============================================================
   AOOSTAR-X-Community 后台通用脚本
   ------------------------------------------------------------
   只做「模板不方便写」的那部分：图标内联、开关联动、分段控件、
   弹窗、提示条自动消失。表单仍然可以纯 HTML 提交（没有 JS 也能用）。
   ============================================================ */
(function () {
  'use strict';

  /* ---------------------------------------------------------- 图标 */
  var spriteCache = null;

  function spriteText(base) {
    if (spriteCache !== null) return spriteCache;
    // 同步 XHR 只在启动时跑一次：图标需要在首屏渲染前就位，
    // 否则会出现「一大片空白然后突然出现图标」的闪动。
    try {
      var xhr = new XMLHttpRequest();
      xhr.open('GET', base + 'icons.svg', false);
      xhr.send(null);
      spriteCache = xhr.status >= 200 && xhr.status < 300 ? xhr.responseText : '';
    } catch (e) {
      spriteCache = '';
    }
    return spriteCache;
  }

  function inlineIcons() {
    var host = document.querySelector('[data-aox-icons]');
    if (!host) return;
    var base = host.getAttribute('data-aox-icons');
    var text = spriteText(base);
    if (!text) return;
    // 整段 <svg> 直接插进文档：<symbol> 只有在 SVG 上下文里才是 SVG 元素。
    //
    // 不能用 div.innerHTML 塞 —— HTML 解析器会把 <symbol> 当成未知 HTML 元素，
    // 丢掉 viewBox / fill / stroke 这些 SVG 属性，图标就退化成一堆
    // 黑色默认样式的空路径（深色底上完全看不见）。
    // DOMParser 按 XML 解析则是合规的 SVG，属性一个不丢。
    var doc = null;
    try {
      doc = new DOMParser().parseFromString(text, 'image/svg+xml');
    } catch (e) {
      doc = null;
    }
    if (!doc || !doc.documentElement) return;
    var root = doc.documentElement;
    root.setAttribute('aria-hidden', 'true');
    root.setAttribute('style', 'position:absolute;width:0;height:0;overflow:hidden');
    // 补上命名空间，个别浏览器解析 XML 时会丢
    if (!root.getAttribute('xmlns')) {
      root.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    }
    document.body.insertBefore(root, document.body.firstChild);
  }

  /* ---------------------------------------------------------- 开关 */
  function wireSwitches() {
    document.querySelectorAll('.aox-switch-wrap').forEach(function (wrap) {
      var input = wrap.querySelector('input[type="checkbox"]');
      var knob = wrap.querySelector('.aox-switch');
      if (!input || !knob) return;
      var sync = function () {
        knob.classList.toggle('is-on', input.checked);
        knob.setAttribute('aria-checked', input.checked ? 'true' : 'false');
      };
      sync();
      input.addEventListener('change', sync);
      // 点开关本体也能切换（label 包不住时靠这段）
      knob.addEventListener('click', function () {
        if (input.disabled) return;
        input.checked = !input.checked;
        input.dispatchEvent(new Event('change', { bubbles: true }));
      });
    });
  }

  /* ---------------------------------------------------------- 分段控件 */
  function wireSegments() {
    document.querySelectorAll('[data-aox-seg]').forEach(function (seg) {
      var input = seg.getAttribute('data-aox-seg');
      var hidden = input ? document.getElementById(input) : null;
      var items = seg.querySelectorAll('[data-value]');
      var mark = function (value) {
        items.forEach(function (it) {
          it.classList.toggle('is-on', String(it.getAttribute('data-value')) === String(value));
          it.setAttribute('aria-pressed',
            String(it.getAttribute('data-value')) === String(value) ? 'true' : 'false');
        });
      };
      if (hidden) mark(hidden.value);
      items.forEach(function (it) {
        it.addEventListener('click', function () {
          if (hidden) {
            hidden.value = it.getAttribute('data-value');
            hidden.dispatchEvent(new Event('change', { bubbles: true }));
          }
          mark(it.getAttribute('data-value'));
          var form = seg.getAttribute('data-aox-submit');
          if (form) {
            var el = document.getElementById(form);
            if (el) el.submit();
          }
        });
      });
    });
  }

  /* ---------------------------------------------------------- 步进器 */
  function wireSteppers() {
    document.querySelectorAll('[data-aox-step]').forEach(function (box) {
      var hidden = document.getElementById(box.getAttribute('data-aox-step'));
      var label = box.querySelector('.aox-val');
      var min = Number(box.getAttribute('data-min') || 0);
      var max = Number(box.getAttribute('data-max') || 9999);
      var unit = box.getAttribute('data-unit') || '';
      var values = box.getAttribute('data-values');
      var list = values ? values.split(',') : null;
      if (!hidden || !label) return;

      var render = function () {
        label.textContent = hidden.value + unit;
      };
      render();

      box.querySelectorAll('[data-dir]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          var dir = Number(btn.getAttribute('data-dir'));
          var cur = hidden.value;
          if (list) {
            var idx = list.indexOf(cur);
            if (idx < 0) idx = 0;
            idx = (idx + dir + list.length) % list.length;
            hidden.value = list[idx];
          } else {
            var next = Number(cur) + dir;
            if (!isFinite(next)) next = min;
            next = Math.min(max, Math.max(min, next));
            hidden.value = String(next);
          }
          render();
          hidden.dispatchEvent(new Event('change', { bubbles: true }));
        });
      });
    });
  }

  /* ---------------------------------------------------------- 弹窗 */
  function wireModals() {
    document.querySelectorAll('[data-aox-open]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var modal = document.getElementById(btn.getAttribute('data-aox-open'));
        if (modal) modal.classList.add('is-open');
      });
    });
    document.querySelectorAll('[data-aox-close]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var modal = btn.closest('.aox-modal');
        if (modal) modal.classList.remove('is-open');
      });
    });
    document.querySelectorAll('.aox-modal').forEach(function (modal) {
      modal.addEventListener('click', function (ev) {
        if (ev.target === modal) modal.classList.remove('is-open');
      });
    });
    document.addEventListener('keydown', function (ev) {
      if (ev.key !== 'Escape') return;
      document.querySelectorAll('.aox-modal.is-open').forEach(function (m) {
        m.classList.remove('is-open');
      });
    });
  }

  /* ---------------------------------------------------------- 提示条 */
  function wireToasts() {
    var nodes = document.querySelectorAll('.aox-toast');
    if (!nodes.length) return;
    var reduce = window.matchMedia &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.setTimeout(function () {
      nodes.forEach(function (n) {
        if (reduce) {
          n.remove();
          return;
        }
        n.style.transition = 'opacity .25s ease, transform .25s ease';
        n.style.opacity = '0';
        n.style.transform = 'translateY(-8px)';
        window.setTimeout(function () { n.remove(); }, 260);
      });
    }, 2600);
  }

  /* ---------------------------------------------------------- 危险操作确认 */
  function wireConfirms() {
    document.querySelectorAll('[data-aox-confirm]').forEach(function (el) {
      el.addEventListener('click', function (ev) {
        if (!window.confirm(el.getAttribute('data-aox-confirm'))) {
          ev.preventDefault();
          ev.stopPropagation();
        }
      });
    });
  }

  /* ---------------------------------------------------------- 密码可见切换 */
  function wirePasswordToggles() {
    document.querySelectorAll('[data-aox-pw]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var input = document.getElementById(btn.getAttribute('data-aox-pw'));
        if (!input) return;
        var show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        btn.classList.toggle('is-on', show);
        btn.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
      });
    });
  }

  /* ---------------------------------------------------------- 面板库操作 */
  function wireLibrary() {
    // 启用开关：直接调接口，成功后刷新列表状态
    document.querySelectorAll('[data-panel-toggle]').forEach(function (sw) {
      var input = sw.querySelector('input[type="checkbox"]');
      if (!input) return;
      input.addEventListener('change', function () {
        var id = input.getAttribute('data-panel-id');
        var body = new URLSearchParams();
        body.set('id', id);
        body.set('checked', input.checked ? '1' : '0');
        fetch(sw.getAttribute('data-panel-toggle'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: body.toString()
        }).then(function (r) { return r.json(); }).then(function (res) {
          if (!res || !res.ok) {
            input.checked = !input.checked;
            input.dispatchEvent(new Event('change', { bubbles: true }));
            toast('切换失败', 'error');
          }
        }).catch(function () {
          input.checked = !input.checked;
          input.dispatchEvent(new Event('change', { bubbles: true }));
          toast('切换失败：网络错误', 'error');
        });
      });
    });

    // 删除面板
    document.querySelectorAll('[data-panel-delete]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var id = btn.getAttribute('data-panel-delete');
        var name = btn.getAttribute('data-panel-name') || id;
        if (!window.confirm('确定删除面板「' + name + '」吗？此操作不可撤销。')) return;
        var body = new URLSearchParams();
        body.set('id', id);
        fetch(btn.getAttribute('data-panel-action'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: body.toString()
        }).then(function (r) { return r.json(); }).then(function (res) {
          if (res && res.ok) {
            var card = btn.closest('[data-panel-card]');
            if (card) card.remove();
            toast('已删除', 'success');
          } else {
            toast((res && res.error) || '删除失败', 'error');
          }
        }).catch(function () { toast('删除失败：网络错误', 'error'); });
      });
    });

    // 复制面板
    document.querySelectorAll('[data-panel-copy]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var body = new URLSearchParams();
        body.set('id', btn.getAttribute('data-panel-copy'));
        fetch(btn.getAttribute('data-panel-action'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: body.toString()
        }).then(function (r) { return r.json(); }).then(function (res) {
          if (res && res.ok) {
            toast('已复制为「' + res.name + '」', 'success');
            window.setTimeout(function () { window.location.reload(); }, 700);
          } else {
            toast((res && res.error) || '复制失败', 'error');
          }
        }).catch(function () { toast('复制失败：网络错误', 'error'); });
      });
    });

    // 轮换顺序：上移 / 下移
    document.querySelectorAll('[data-rotate-move]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var dir = btn.getAttribute('data-rotate-move');
        var body = new URLSearchParams();
        body.set('id', btn.getAttribute('data-rotate-id'));
        body.set('dir', dir);
        body.set('op', dir);      // 两个名字都发：后端历史上只认 op
        fetch(btn.getAttribute('data-rotate-action'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: body.toString()
        }).then(function (r) { return r.json(); }).then(function (res) {
          if (res && res.ok) window.location.reload();
          else toast((res && res.error) || '调整失败', 'error');
        }).catch(function () { toast('调整失败：网络错误', 'error'); });
      });
    });

    // 加入 / 移出轮换
    document.querySelectorAll('[data-rotate-add], [data-rotate-remove]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var body = new URLSearchParams();
        var add = btn.hasAttribute('data-rotate-add');
        body.set('id', btn.getAttribute(add ? 'data-rotate-add' : 'data-rotate-remove'));
        body.set('op', add ? 'add' : 'remove');
        fetch(btn.getAttribute('data-rotate-action'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: body.toString()
        }).then(function (r) { return r.json(); }).then(function (res) {
          if (res && res.ok) window.location.reload();
          else toast((res && res.error) || '操作失败', 'error');
        }).catch(function () { toast('操作失败：网络错误', 'error'); });
      });
    });
  }

  /* ---------------------------------------------------------- 概览页轮询 */
  function wireOverview() {
    var root = document.querySelector('[data-aox-status]');
    if (!root) return;
    var url = root.getAttribute('data-aox-status');
    var preview = document.getElementById('liveScreen');
    var previewUrl = root.getAttribute('data-aox-panel');

    var setText = function (key, value, unit) {
      var el = root.querySelector('[data-k="' + key + '"]');
      if (!el) return;
      var num = (value === null || value === undefined) ? '—' : value;
      el.innerHTML = '';
      el.appendChild(document.createTextNode(String(num)));
      if (unit) {
        var s = document.createElement('small');
        s.textContent = unit;
        el.appendChild(s);
      }
    };
    var setBar = function (key, pct) {
      var el = root.querySelector('[data-bar="' + key + '"]');
      if (!el) return;
      var p = Number(pct);
      el.style.width = (isFinite(p) ? Math.max(0, Math.min(100, p)) : 0) + '%';
    };

    var refresh = function () {
      fetch(url, { headers: { 'Accept': 'application/json' } })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (!data || !data.ok) return;
          var m = data.metrics || {};
          setText('cpu_percent', m.cpu_percent, '%');
          setBar('cpu_percent', m.cpu_percent);
          setText('cpu_temperature', m.cpu_temperature, '℃');
          setBar('cpu_temperature', m.cpu_temperature);
          setText('memory_usage', m.memory_usage, '%');
          setBar('memory_usage', m.memory_usage);
          setText('net_download_speed', m.net_download_speed, '');
          setBar('net_download_speed', null);

          var badge = root.querySelector('[data-k="screen_state"]');
          if (badge) {
            badge.className = 'aox-badge ' + (data.screen_on ? 'is-ok' : '');
            badge.innerHTML = '<i class="aox-dot ' + (data.screen_on ? 'is-ok' : '') + '"></i>' +
              (data.screen_on ? '副屏已开启' : '副屏已关闭');
          }
          var link = root.querySelector('[data-k="serial_state"]');
          if (link) {
            link.textContent = data.serial ? '已连接' : '未连接';
            link.className = data.serial ? 'mono' : 'mono t3';
          }
          var rot = root.querySelector('[data-k="rotate_left"]');
          if (rot) rot.textContent = data.rotate_left + 's';
        })
        .catch(function () { /* 下一轮再试 */ });
    };

    refresh();
    window.setInterval(refresh, 2000);

    if (preview && previewUrl) {
      var tick = function () {
        preview.src = previewUrl + '?t=' + Date.now();
      };
      // 首屏先等 1 秒，避开和 /api/status 抢带宽
      window.setTimeout(tick, 1200);
      window.setInterval(tick, 5000);
    }
  }

  /* ---------------------------------------------------------- 小工具 */
  function toast(message, kind) {
    var host = document.getElementById('alertContainer');
    if (!host) return;
    var el = document.createElement('div');
    el.className = 'aox-toast ' + (kind === 'success' ? 'is-success'
      : kind === 'error' ? 'is-error' : 'is-warn');
    el.textContent = message;
    host.appendChild(el);
    window.setTimeout(function () { el.remove(); }, 2600);
  }

  /* ---------------------------------------------------------- 启动 */
  function boot() {
    inlineIcons();
    wireSwitches();
    wireSegments();
    wireSteppers();
    wireModals();
    wireToasts();
    wireConfirms();
    wirePasswordToggles();
    wireLibrary();
    wireOverview();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
