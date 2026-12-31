/*
 * V2Components — the Phase 1 design-system primitives (vanilla DOM,
 * framework-agnostic so the eventual SPA framework choice can reuse
 * the same contracts):
 *   DataTable      rows + columns + honest meta footer ("Showing...")
 *   SearchPicker   search-first combo with keyboard-friendly results
 *   StoryTimeline  sequence view for story-engine events
 *   Dialog         promise-based confirm()
 * Every renderer escapes text content; nothing injects raw HTML
 * from data.
 */
(function () {
  'use strict';

  function el(tag, text, className) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

  /* columns: [{key, label, format?(value,row)}]; meta: listing meta or null */
  function DataTable(opts) {
    var mount = opts.mount;
    clear(mount);
    var table = el('table');
    var thead = el('thead');
    var headRow = el('tr');
    opts.columns.forEach(function (col) { headRow.appendChild(el('th', col.label)); });
    if (opts.rowActions) headRow.appendChild(el('th', ''));
    thead.appendChild(headRow);
    table.appendChild(thead);
    var tbody = el('tbody');
    (opts.rows || []).forEach(function (row) {
      var tr = el('tr');
      opts.columns.forEach(function (col) {
        var value = row[col.key];
        tr.appendChild(el('td', col.format ? col.format(value, row) : value));
      });
      if (opts.rowActions) {
        var td = el('td');
        opts.rowActions.forEach(function (action) {
          var btn = el('button', action.label, 'secondary');
          btn.type = 'button';
          btn.addEventListener('click', function () { action.onClick(row); });
          td.appendChild(btn);
        });
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    });
    if (!opts.rows || !opts.rows.length) {
      var emptyRow = el('tr');
      var emptyCell = el('td', opts.emptyText || 'No records found.');
      emptyCell.colSpan = opts.columns.length + (opts.rowActions ? 1 : 0);
      emptyRow.appendChild(emptyCell);
      tbody.appendChild(emptyRow);
    }
    table.appendChild(tbody);
    mount.appendChild(table);
    if (opts.meta && opts.meta.showing_text) {
      mount.appendChild(el('div', opts.meta.showing_text, 'meta-text'));
    }
  }

  /* load(q) -> Promise<items[{id,label}]>; onSelect(item) */
  function SearchPicker(opts) {
    var mount = opts.mount;
    clear(mount);
    var input = el('input');
    input.type = 'search';
    input.placeholder = opts.placeholder || 'Search…';
    input.setAttribute('aria-label', opts.placeholder || 'Search');
    var results = el('ul', null, 'picker-results');
    mount.appendChild(input);
    mount.appendChild(results);

    function run() {
      var q = input.value.trim();
      Promise.resolve()
        .then(function () { return opts.load(q); })
        .then(function (items) {
          clear(results);
          (items || []).forEach(function (item) {
            var li = el('li');
            var btn = el('button', item.label);
            btn.type = 'button';
            btn.addEventListener('click', function () {
              input.value = item.label;
              clear(results);
              if (opts.onSelect) opts.onSelect(item);
            });
            li.appendChild(btn);
            results.appendChild(li);
          });
        })
        .catch(function (err) {
          clear(results);
          var li = el('li', err.message, 'error-text');
          results.appendChild(li);
        });
    }
    var timer = null;
    input.addEventListener('input', function () {
      if (timer) clearTimeout(timer);
      timer = setTimeout(run, 180);
    });
    input.addEventListener('focus', run);
    return { refresh: run, input: input };
  }

  /* events: plain story dicts {date, badge, title, detail} */
  function StoryTimeline(opts) {
    var mount = opts.mount;
    clear(mount);
    var list = el('ul', null, 'story-list');
    (opts.events || []).forEach(function (ev) {
      var li = el('li');
      li.appendChild(el('span', ev.date || '', 'story-date'));
      if (ev.badge) li.appendChild(el('span', ev.badge, 'story-badge'));
      li.appendChild(el('span', ev.title || ''));
      if (ev.detail) li.appendChild(el('span', ev.detail, 'story-detail'));
      list.appendChild(li);
    });
    if (!opts.events || !opts.events.length) {
      list.appendChild(el('li', opts.emptyText || 'No events yet.', 'meta-text'));
    }
    mount.appendChild(list);
    if (opts.meta && opts.meta.showing_text) {
      mount.appendChild(el('div', opts.meta.showing_text, 'meta-text'));
    }
  }

  function Dialog(opts) {
    return new Promise(function (resolve) {
      var backdrop = el('div', null, 'dialog-backdrop');
      var box = el('div', null, 'dialog');
      box.appendChild(el('h3', opts.title || 'Confirm'));
      box.appendChild(el('p', opts.body || ''));
      var row = el('div', null, 'row');
      var confirmBtn = el('button', opts.confirmLabel || 'Confirm');
      var cancelBtn = el('button', opts.cancelLabel || 'Cancel', 'secondary');
      function done(value) {
        if (backdrop.parentNode) backdrop.parentNode.removeChild(backdrop);
        resolve(value);
      }
      confirmBtn.type = 'button';
      cancelBtn.type = 'button';
      confirmBtn.addEventListener('click', function () { done(true); });
      cancelBtn.addEventListener('click', function () { done(false); });
      row.appendChild(confirmBtn);
      row.appendChild(cancelBtn);
      box.appendChild(row);
      backdrop.appendChild(box);
      document.body.appendChild(backdrop);
      confirmBtn.focus();
    });
  }

  window.V2Components = {
    DataTable: DataTable,
    SearchPicker: SearchPicker,
    StoryTimeline: StoryTimeline,
    Dialog: Dialog,
    el: el,
    clear: clear
  };
})();
