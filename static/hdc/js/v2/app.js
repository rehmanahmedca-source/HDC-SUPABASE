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
      ['Projects', 'Project + stages + team in one sitting. Live in Phase 2 — open the Projects tab.'],
      ['People', 'One person, one record, every role. Live in Phase 2 — open the People tab.'],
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

  var PERSON_ROLES = ['worker', 'subcontractor', 'office_staff', 'party', 'supplier'];

  function mountPeople(view) {
    C.clear(view);
    var detailCard = card('Person detail');
    var detailMount = C.el('div', 'Select View on a person to see roles and actions.');
    detailCard.appendChild(detailMount);

    var listCard = card('People — one record, many roles');
    var controls = C.el('div', null, 'row');
    var search = C.el('input');
    search.type = 'search';
    search.placeholder = 'Search name or phone…';
    var roleSel = C.el('select');
    roleSel.appendChild(C.el('option', 'All roles'));
    roleSel.value = '';
    PERSON_ROLES.forEach(function (r) {
      var o = C.el('option', r);
      o.value = r;
      roleSel.appendChild(o);
    });
    controls.appendChild(search);
    controls.appendChild(roleSel);
    listCard.appendChild(controls);
    var listMount = C.el('div');
    listCard.appendChild(listMount);
    view.appendChild(listCard);
    view.appendChild(detailCard);

    function showDetail(person) {
      C.clear(detailMount);
      detailMount.appendChild(C.el('h3', person.name + (person.is_void ? ' (voided)' : '')));
      if (person.phone) detailMount.appendChild(C.el('p', 'Phone: ' + person.phone));
      var roleText = (person.roles || []).map(function (r) {
        return r.role + (r.trade ? ' (' + r.trade + ')' : '') + (r.is_active ? '' : ' [inactive]');
      }).join(', ');
      detailMount.appendChild(C.el('p', 'Roles: ' + (roleText || 'none')));
      var btn = C.el('button', person.is_void ? 'Restore person' : 'Void person',
                     person.is_void ? '' : 'secondary');
      btn.type = 'button';
      btn.addEventListener('click', function () {
        var path = '/persons/' + person.id + (person.is_void ? '/restore' : '/void');
        window.V2API.post(path, {})
          .then(function (payload) { showDetail(payload.data); load(); })
          .catch(function (err) { detailMount.appendChild(C.el('p', err.message, 'error-text')); });
      });
      detailMount.appendChild(btn);
    }

    function load() {
      var params = { q: search.value.trim(), per_page: 25 };
      if (roleSel.value) params.role = roleSel.value;
      return window.V2API.list('/persons', params)
        .then(function (payload) {
          C.DataTable({
            mount: listMount,
            columns: [
              { key: 'id', label: '#' },
              { key: 'name', label: 'Name' },
              { key: 'phone', label: 'Phone', format: function (v) { return v || '—'; } },
              { key: 'roles', label: 'Roles', format: function (v) { return (v || []).map(function (r) { return r.role; }).join(', ') || '—'; } },
              { key: 'is_void', label: 'Status', format: function (v) { return v ? 'Voided' : 'Active'; } }
            ],
            rows: payload.data,
            meta: payload.meta,
            emptyText: 'No people match.',
            rowActions: [{ label: 'View', onClick: showDetail }]
          });
        })
        .catch(function (err) {
          C.clear(listMount);
          listMount.appendChild(C.el('p', err.message, 'error-text'));
        });
    }
    search.addEventListener('input', load);
    roleSel.addEventListener('change', load);

    var createCard = card('Add a person (once — roles serve every flow)');
    var form = C.el('div', null, 'row');
    var nameIn = C.el('input'); nameIn.type = 'text'; nameIn.placeholder = 'Full name';
    var phoneIn = C.el('input'); phoneIn.type = 'text'; phoneIn.placeholder = 'Phone (optional)';
    var roleIn = C.el('select');
    PERSON_ROLES.forEach(function (r) { var o = C.el('option', r); o.value = r; roleIn.appendChild(o); });
    var tradeIn = C.el('input'); tradeIn.type = 'text'; tradeIn.placeholder = 'Trade (optional)';
    var addBtn = C.el('button', 'Add person'); addBtn.type = 'button';
    var msg = C.el('span', null, 'error-text');
    [nameIn, phoneIn, roleIn, tradeIn, addBtn, msg].forEach(function (n) { form.appendChild(n); });
    createCard.appendChild(form);
    view.appendChild(createCard);
    addBtn.addEventListener('click', function () {
      msg.textContent = '';
      window.V2API.post('/persons', {
        name: nameIn.value.trim(), phone: phoneIn.value.trim() || undefined,
        roles: [{ role: roleIn.value, trade: tradeIn.value.trim() || undefined }]
      }).then(function (payload) {
        nameIn.value = ''; phoneIn.value = ''; tradeIn.value = '';
        msg.textContent = 'Added #' + payload.data.id + ' ' + payload.data.name;
        load();
      }).catch(function (err) { msg.textContent = err.message; });
    });

    load();
  }

  function mountProjects(view) {
    C.clear(view);
    var detailCard = card('Project detail');
    var detailMount = C.el('div', 'Select View on a project to see its stages and team.');
    detailCard.appendChild(detailMount);

    var listCard = card('Projects');
    var listMount = C.el('div');
    listCard.appendChild(listMount);
    view.appendChild(listCard);
    view.appendChild(detailCard);

    function showDetail(project) {
      C.clear(detailMount);
      detailMount.appendChild(C.el('h3', project.name + ' (' + project.code + ')'));
      detailMount.appendChild(C.el('p', 'Stages: ' +
        ((project.stages || []).map(function (s) { return s.name; }).join(' · ') || 'none yet')));
      detailMount.appendChild(C.el('p', 'Team: ' +
        ((project.team || []).map(function (t) {
          return t.name + (t.role_on_project ? ' (' + t.role_on_project + ')' : '');
        }).join(' · ') || 'none yet')));
      var stageRow = C.el('div', null, 'row');
      var stageIn = C.el('input'); stageIn.type = 'text'; stageIn.placeholder = 'New stage name';
      var stageBtn = C.el('button', 'Add stage', 'secondary'); stageBtn.type = 'button';
      var stageMsg = C.el('span', null, 'error-text');
      stageRow.appendChild(stageIn); stageRow.appendChild(stageBtn); stageRow.appendChild(stageMsg);
      detailMount.appendChild(stageRow);
      stageBtn.addEventListener('click', function () {
        window.V2API.post('/projects/' + project.id + '/stages', { name: stageIn.value.trim() })
          .then(function () { stageIn.value = ''; return loadDetail(project.id); })
          .catch(function (err) { stageMsg.textContent = err.message; });
      });
    }

    function loadDetail(id) {
      return window.V2API.get('/projects/' + id)
        .then(function (payload) { showDetail(payload.data); })
        .catch(function (err) {
          C.clear(detailMount);
          detailMount.appendChild(C.el('p', err.message, 'error-text'));
        });
    }

    function load() {
      return window.V2API.list('/projects', { per_page: 25 })
        .then(function (payload) {
          C.DataTable({
            mount: listMount,
            columns: [
              { key: 'id', label: '#' },
              { key: 'name', label: 'Project' },
              { key: 'code', label: 'Code' },
              { key: 'stages_count', label: 'Stages' },
              { key: 'team_count', label: 'Team' }
            ],
            rows: payload.data,
            meta: payload.meta,
            emptyText: 'No projects yet — use the wizard below.',
            rowActions: [{ label: 'View', onClick: function (p) { loadDetail(p.id); } }]
          });
        })
        .catch(function (err) {
          C.clear(listMount);
          listMount.appendChild(C.el('p', err.message, 'error-text'));
        });
    }

    var wiz = card('New project wizard — project + stages + team, one sitting');
    var nameIn = C.el('input'); nameIn.type = 'text'; nameIn.placeholder = 'Project name';
    var codeIn = C.el('input'); codeIn.type = 'text'; codeIn.placeholder = 'Code (auto if blank)';
    var clientIn = C.el('input'); clientIn.type = 'text'; clientIn.placeholder = 'Client (optional)';
    var stagesIn = C.el('textarea');
    stagesIn.placeholder = 'Stages — one per line';
    stagesIn.rows = 4;
    stagesIn.style.minWidth = '260px';
    var teamMount = C.el('div');
    var teamPicked = [];
    var teamLabel = C.el('p', 'Team: nobody picked yet. Search people and click to add.', 'meta-text');
    C.SearchPicker({
      mount: teamMount,
      placeholder: 'Search people to add to team…',
      load: function (q) {
        return window.V2API.list('/persons', { q: q, per_page: 8 }).then(function (payload) {
          return payload.data.map(function (p) { return { id: p.id, label: p.name }; });
        });
      },
      onSelect: function (item) {
        if (!teamPicked.some(function (t) { return t.id === item.id; })) {
          teamPicked.push(item);
        }
        teamLabel.textContent = 'Team: ' + teamPicked.map(function (t) { return t.name || t.label; }).join(', ');
      }
    });
    var createBtn = C.el('button', 'Create project with stages + team');
    createBtn.type = 'button';
    var wizMsg = C.el('span', null, 'error-text');
    [nameIn, codeIn, clientIn].forEach(function (n) { wiz.appendChild(n); });
    wiz.appendChild(C.el('div'));
    wiz.appendChild(stagesIn);
    wiz.appendChild(teamMount);
    wiz.appendChild(teamLabel);
    var btnRow = C.el('div', null, 'row');
    btnRow.appendChild(createBtn);
    btnRow.appendChild(wizMsg);
    wiz.appendChild(btnRow);
    view.appendChild(wiz);

    createBtn.addEventListener('click', function () {
      wizMsg.textContent = '';
      var stages = stagesIn.value.split('\n').map(function (s) { return s.trim(); })
        .filter(function (s) { return s.length > 0; });
      window.V2API.post('/projects', {
        name: nameIn.value.trim(),
        code: codeIn.value.trim() || undefined,
        client: clientIn.value.trim() || undefined,
        stages: stages,
        team: teamPicked.map(function (t) { return { person_id: t.id }; })
      }).then(function (payload) {
        wizMsg.textContent = '';
        showDetail(payload.data);
        load();
      }).catch(function (err) { wizMsg.textContent = err.message; });
    });

    load();
  }

  function mountMaterials(view) {
    C.clear(view);
    var listCard = card('Materials — category is a tag');
    var search = C.el('input');
    search.type = 'search';
    search.placeholder = 'Search materials…';
    var catDl = C.el('datalist');
    catDl.id = 'v2-category-list';
    listCard.appendChild(search);
    listCard.appendChild(catDl);
    var listMount = C.el('div');
    listCard.appendChild(listMount);
    view.appendChild(listCard);

    function load() {
      return window.V2API.list('/materials', { q: search.value.trim(), per_page: 25 })
        .then(function (payload) {
          C.DataTable({
            mount: listMount,
            columns: [
              { key: 'id', label: '#' },
              { key: 'name', label: 'Material' },
              { key: 'unit', label: 'Unit' },
              { key: 'category', label: 'Category', format: function (v) { return v ? v.name : '—'; } }
            ],
            rows: payload.data,
            meta: payload.meta,
            emptyText: 'No materials match.'
          });
        })
        .catch(function (err) {
          C.clear(listMount);
          listMount.appendChild(C.el('p', err.message, 'error-text'));
        });
    }
    search.addEventListener('input', load);

    window.V2API.get('/materials/categories').then(function (payload) {
      (payload.data || []).forEach(function (c) {
        var o = C.el('option');
        o.value = c.name;
        catDl.appendChild(o);
      });
    }).catch(function () {});

    var createCard = card('Add a material');
    var form = C.el('div', null, 'row');
    var nameIn = C.el('input'); nameIn.type = 'text'; nameIn.placeholder = 'Material name';
    var unitIn = C.el('input'); unitIn.type = 'text'; unitIn.placeholder = 'Unit (e.g. KG)'; unitIn.style.width = '130px';
    var catIn = C.el('input'); catIn.type = 'text'; catIn.placeholder = 'Category (new = creates)';
    catIn.setAttribute('list', 'v2-category-list');
    var addBtn = C.el('button', 'Add material'); addBtn.type = 'button';
    var msg = C.el('span', null, 'error-text');
    [nameIn, unitIn, catIn, addBtn, msg].forEach(function (n) { form.appendChild(n); });
    createCard.appendChild(form);
    view.appendChild(createCard);
    addBtn.addEventListener('click', function () {
      msg.textContent = '';
      window.V2API.post('/materials', {
        name: nameIn.value.trim(),
        unit: unitIn.value.trim() || undefined,
        category_name: catIn.value.trim() || undefined
      }).then(function (payload) {
        nameIn.value = ''; unitIn.value = ''; catIn.value = '';
        msg.textContent = 'Added #' + payload.data.id + ' ' + payload.data.name;
        load();
      }).catch(function (err) { msg.textContent = err.message; });
    });

    load();
  }

  var view = document.getElementById('v2-view');
  if (!view) return;
  var path = window.location.pathname;
  if (path.indexOf('/v2/demo') === 0) mountDemo(view);
  else if (path.indexOf('/v2/people') === 0) mountPeople(view);
  else if (path.indexOf('/v2/projects') === 0) mountProjects(view);
  else if (path.indexOf('/v2/materials') === 0) mountMaterials(view);
  else mountShell(view);
})();
