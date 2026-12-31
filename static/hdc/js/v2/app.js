/*
 * Fresh Start v2 shell entry (Phase 1).
 * /v2       — shell landing: the five target areas.
 * /v2/demo  — acceptance demo: supplier list (DataTable), search
 *             picker, quick-add form (POST /api/v1/suppliers) and a
 *             story timeline, composed ONLY from V2Components +
 *             V2API. This is the Phase 1 exit-criterion demo.
 */
(function () {
  'use strict';

  var C = window.V2Components;

  function card(title) {
    var div = C.el('div', null, 'card');
    if (title) div.appendChild(C.el('h2', title));
    return div;
  }

  function mountShell(view) {
    C.clear(view);
    var areas = C.el('div', null, 'areas');
    [
      ['Today', 'What happened today, and what needs attention. Lands in Phase 5.'],
      ['Projects', 'Project + stages + team in one sitting. Lands in Phase 2.'],
      ['People', 'One person, one record, every role. Lands in Phase 2.'],
      ['Stock', 'Order → receive → use, chained. Lands in Phase 3.'],
      ['Money', 'One door, one journal. Lands in Phase 4.']
    ].forEach(function (pair) {
      var div = C.el('div', null, 'card');
      div.appendChild(C.el('h3', pair[0]));
      div.appendChild(C.el('p', pair[1]));
      areas.appendChild(div);
    });
    view.appendChild(areas);
    var link = C.el('p');
    var a = C.el('a', 'Open the components demo →');
    a.href = '/v2/demo';
    link.appendChild(a);
    view.appendChild(link);
  }

  function mountDemo(view) {
    C.clear(view);

    var listCard = card('Suppliers — DataTable + listing meta');
    var listMount = C.el('div');
    listCard.appendChild(listMount);
    view.appendChild(listCard);

    var storyCard = card('Supplier story — StoryTimeline');
    var storyMount = C.el('div', 'Pick a supplier above (or use Search) to load its story.');
    storyCard.appendChild(storyMount);
    view.appendChild(storyCard);

    function loadStory(supplier) {
      C.clear(storyMount);
      storyMount.appendChild(C.el('p', 'Loading story for ' + supplier.name + '…'));
      window.V2API.get('/suppliers/' + supplier.id + '/story')
        .then(function (payload) {
          C.clear(storyMount);
          var totals = payload.data.totals || {};
          var bits = [];
          if (totals.ordered !== undefined) bits.push('Ordered Rs ' + Number(totals.ordered).toLocaleString('en-PK'));
          if (totals.delivered !== undefined) bits.push('Delivered Rs ' + Number(totals.delivered).toLocaleString('en-PK'));
          if (totals.paid !== undefined) bits.push('Paid Rs ' + Number(totals.paid).toLocaleString('en-PK'));
          if (bits.length) storyMount.appendChild(C.el('p', bits.join(' · ')));
          C.StoryTimeline({
            mount: storyMount,
            events: payload.data.events,
            meta: payload.meta,
            emptyText: 'Nothing recorded for this supplier yet.'
          });
        })
        .catch(function (err) {
          C.clear(storyMount);
          storyMount.appendChild(C.el('p', err.message, 'error-text'));
        });
    }

    function loadSuppliers(q) {
      return window.V2API.list('/suppliers', { q: q || '', per_page: 10 })
        .then(function (payload) {
          C.DataTable({
            mount: listMount,
            columns: [
              { key: 'id', label: '#' },
              { key: 'name', label: 'Supplier' }
            ],
            rows: payload.data,
            meta: payload.meta,
            emptyText: 'No suppliers match.',
            rowActions: [{ label: 'Story', onClick: loadStory }]
          });
          return payload.data;
        })
        .catch(function (err) {
          C.clear(listMount);
          listMount.appendChild(C.el('p', err.message, 'error-text'));
          return [];
        });
    }

    var pickerCard = card('Search picker + quick add (writes via /api/v1)');
    var pickerMount = C.el('div');
    pickerCard.appendChild(pickerMount);
    var addRow = C.el('div', null, 'row');
    var nameInput = C.el('input');
    nameInput.type = 'text';
    nameInput.placeholder = 'New supplier name';
    nameInput.setAttribute('aria-label', 'New supplier name');
    var addBtn = C.el('button', 'Quick-add supplier');
    addBtn.type = 'button';
    var addMsg = C.el('span', null, 'error-text');
    addRow.appendChild(nameInput);
    addRow.appendChild(addBtn);
    addRow.appendChild(addMsg);
    pickerCard.appendChild(addRow);
    view.appendChild(pickerCard);

    C.SearchPicker({
      mount: pickerMount,
      placeholder: 'Search suppliers…',
      load: function (q) {
        return window.V2API.list('/suppliers', { q: q, per_page: 8 })
          .then(function (payload) {
            return payload.data.map(function (s) { return { id: s.id, label: s.name }; });
          });
      },
      onSelect: function (item) { loadStory({ id: item.id, name: item.label }); }
    });

    addBtn.addEventListener('click', function () {
      var name = nameInput.value.trim();
      addMsg.textContent = '';
      if (!name) { addMsg.textContent = 'Type a name first.'; return; }
      window.V2API.post('/suppliers', { name: name })
        .then(function (payload) {
          nameInput.value = '';
          addMsg.textContent = 'Added #' + payload.data.id + ' ' + payload.data.name;
          loadSuppliers('');
        })
        .catch(function (err) { addMsg.textContent = err.message; });
    });

    var dbCheck = C.el('p', null, 'meta-text');
    view.appendChild(dbCheck);
    window.V2API.get('/health')
      .then(function (payload) {
        dbCheck.textContent = 'API health: ' + payload.data.status +
          ' (db: ' + (payload.data.db ? 'ok' : 'down') + ')';
      })
      .catch(function () { dbCheck.textContent = 'API health: unreachable'; });

    loadSuppliers('');
  }

  var view = document.getElementById('v2-view');
  if (!view) return;
  if (window.location.pathname.indexOf('/v2/demo') === 0) mountDemo(view);
  else mountShell(view);
})();
