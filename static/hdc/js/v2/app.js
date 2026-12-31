/* V2API resolves with the full envelope {ok, data, meta}; list/detail
   handlers below unwrap .data (the canonical pattern). Several mounts
   treated the envelope itself as the payload and silently rendered
   empty — found by screen-driven end-to-end testing. */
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
      ['Today', 'What happened today, and what needs attention. Live in Phase 5 — open the Today tab.']
      ['Projects', 'Project + stages + team in one sitting. Live in Phase 2 — open the Projects tab.'],
      ['People', 'One person, one record, every role. Live in Phase 2 — open the People tab.'],
      ['Stock', 'Order → receive → use, chained. Live in Phase 3 — open the Stock tab.'],
      ['Money', 'One door, one journal. Live in Phase 4 — open the Money tab.']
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

  function mountStock(view) {
    C.clear(view);
    var rs = function (v) { return 'Rs ' + Number(v || 0).toLocaleString('en-PK'); };


    /* ---------- stage balance card (delivered / used / lying) ---------- */
    var stageCard = card('Stage balance — delivered, used, and still lying at the stage');
    var stageProjSel = C.el('select');
    var stageStageSel = C.el('select');
    function stageField(label, sel) {
      var w = C.el('label', null, 'field');
      w.appendChild(C.el('span', label));
      w.appendChild(sel);
      return w;
    }
    stageCard.appendChild(stageField('Project', stageProjSel));
    stageCard.appendChild(stageField('Stage', stageStageSel));
    var stageMount = C.el('div', 'Loading…');
    stageCard.appendChild(stageMount);
    view.appendChild(stageCard);

    function stageFill(sel, rows, labelFn) {
      C.clear(sel);
      var all = C.el('option', 'All');
      all.value = '';
      sel.appendChild(all);
      rows.forEach(function (r) {
        var opt = C.el('option', labelFn(r));
        opt.value = r.id;
        sel.appendChild(opt);
      });
    }
    function loadStageBalance() {
      var qs = [];
      if (stageProjSel.value) qs.push('project_id=' + stageProjSel.value);
      if (stageStageSel.value) qs.push('stage_id=' + stageStageSel.value);
      var url = '/stock/stage-balances?per_page=200'
        + (qs.length ? '&' + qs.join('&') : '');
      window.V2API.get(url).then(function (rows) {
        C.clear(stageMount);
        var list = (rows && rows.data) || [];
        if (!list.length) {
          stageMount.appendChild(C.el('p',
            'Nothing delivered yet for this selection.'));
          return;
        }
        C.DataTable({
          mount: stageMount,
          columns: [
            { key: 'stage_name', label: 'Project › Stage',
              format: function (v, r) {
                return [r.project_name, r.stage_name].filter(Boolean).join(' › ');
              } },
            { key: 'material_name', label: 'Material',
              format: function (v, r) { return v + (r.unit ? ' (' + r.unit + ')' : ''); } },
            { key: 'delivered_qty', label: 'Delivered',
              format: function (v) { return Number(v || 0).toLocaleString('en-PK'); } },
            { key: 'used_qty', label: 'Used',
              format: function (v) { return Number(v || 0).toLocaleString('en-PK'); } },
            { key: 'remaining_qty', label: 'Lying (remaining)',
              format: function (v, r) {
                var s = Number(v || 0).toLocaleString('en-PK');
                return r.negative ? '⚠ ' + s + ' — used more than delivered' : s;
              } },
            { key: 'rate_minor', label: 'Rate',
              format: function (v) { return rs(v / 100); } },
            { key: 'delivered_value_minor', label: 'Delivered Rs',
              format: function (v) { return rs(v / 100); } },
            { key: 'used_cost_minor', label: 'Used Rs',
              format: function (v) { return rs(v / 100); } },
            { key: 'remaining_value_minor', label: 'Lying Rs',
              format: function (v) { return rs(v / 100); } }
          ],
          rows: list
        });
      }).catch(function (e) {
        stageMount.textContent = 'Stage balance unavailable: ' + e.message;
      });
    }
    window.V2API.get('/projects?per_page=100').then(function (res) {
      var rows = (res && res.data) || [];
      stageFill(stageProjSel, rows, function (p) { return p.name; });
    });
    stageProjSel.addEventListener('change', function () {
      stageFill(stageStageSel, [], function (s) { return s.name; });
      loadStageBalance();
      var pid = stageProjSel.value;
      if (!pid) return;
      window.V2API.get('/projects/' + pid).then(function (res) {
        stageFill(stageStageSel, (res && res.data && res.data.stages) || [],
          function (s) { return s.name; });
      });
    });
    stageStageSel.addEventListener('change', loadStageBalance);
    loadStageBalance();

    /* ---------- detail card (chain + receive/use) ---------- */
    var detailCard = card('Purchase order detail — chain');
    var detailMount = C.el('div', 'Select View on an order to see its chain, and record deliveries/usages against it.');
    detailCard.appendChild(detailMount);
    view.appendChild(detailCard);
    var currentPO = null;

    var overrideRow = C.el('div', null, 'row');
    overrideRow.style.display = 'none';
    var overrideIn = C.el('input');
    overrideIn.type = 'text';
    overrideIn.placeholder = 'Override reason (accountant/admin only)';
    overrideIn.style.minWidth = '300px';
    var overrideBtn = C.el('button', 'Retry with override', 'secondary');
    overrideBtn.type = 'button';
    var overrideMsg = C.el('span', null, 'error-text');
    overrideRow.appendChild(overrideIn);
    overrideRow.appendChild(overrideBtn);
    overrideRow.appendChild(overrideMsg);
    var pendingRetry = null;
    overrideBtn.addEventListener('click', function () {
      if (!pendingRetry) return;
      var extra = { override_reason: overrideIn.value.trim() };
      pendingRetry(extra).then(function () {
        overrideRow.style.display = 'none';
        pendingRetry = null;
      }).catch(function (err) { overrideMsg.textContent = err.message; });
    });

    function withOverride(promiseFactory, ok) {
      return promiseFactory({}).then(ok).catch(function (err) {
        if (err.code === 'over_delivery' || err.code === 'negative_stock' ||
            err.code === 'override_forbidden') {
          detailMount.appendChild(C.el('p', err.message, 'error-text'));
          if (err.code !== 'override_forbidden') {
            pendingRetry = function (extra) { return promiseFactory(extra).then(ok); };
            overrideRow.style.display = 'flex';
            overrideMsg.textContent = err.code === 'over_delivery'
              ? 'This would deliver more than ordered.'
              : 'This would take stock negative.';
          }
          return;
        }
        throw err;
      });
    }

    function renderDetail(po) {
      currentPO = po;
      C.clear(detailMount);
      detailMount.appendChild(C.el('h3', 'PO #' + po.id + ' — ' +
        (po.material ? po.material.name : '?') +
        (po.is_void ? ' (voided)' : '')));
      detailMount.appendChild(C.el('p',
        (po.supplier ? po.supplier.name : '?') + ' · ' +
        (po.project ? po.project.name : 'no project') + ' / ' +
        (po.stage ? po.stage.name : 'no stage') + ' · Ordered ' + po.quantity +
        ' · Rate ' + rs(po.unit_price) + ' · Total ' + rs(po.total_amount)));
      detailMount.appendChild(C.el('p',
        'Delivered ' + po.delivered_qty + ' · Used ' + po.used_qty +
        ' · Balance ' + po.balance_qty + ' · Still to deliver ' +
        po.remaining_to_deliver));

      /* receive / use forms (chained from this PO) */
      var forms = C.el('div', null, 'row');
      var recvQty = C.el('input'); recvQty.type = 'number'; recvQty.step = 'any';
      recvQty.placeholder = 'Qty received'; recvQty.style.width = '130px';
      var recvChallan = C.el('input'); recvChallan.type = 'text';
      recvChallan.placeholder = 'Challan no (optional)';
      var recvBtn = C.el('button', 'Record delivery'); recvBtn.type = 'button';
      var useQty = C.el('input'); useQty.type = 'number'; useQty.step = 'any';
      useQty.placeholder = 'Qty used'; useQty.style.width = '110px';
      var useBtn = C.el('button', 'Record usage', 'secondary'); useBtn.type = 'button';
      var formMsg = C.el('span', null, 'error-text');
      [recvQty, recvChallan, recvBtn, useQty, useBtn, formMsg].forEach(function (n) { forms.appendChild(n); });
      detailMount.appendChild(forms);
      detailMount.appendChild(overrideRow);

      recvBtn.addEventListener('click', function () {
        formMsg.textContent = '';
        withOverride(function (extra) {
          var body = { quantity: parseFloat(recvQty.value) };
          if (recvChallan.value.trim()) body.challan_no = recvChallan.value.trim();
          Object.assign(body, extra);
          return window.V2API.post('/purchase-orders/' + po.id + '/deliveries', body);
        }, function () { recvQty.value = ''; recvChallan.value = ''; loadDetail(po.id); })
          .catch(function (err) { formMsg.textContent = err.message; });
      });
      useBtn.addEventListener('click', function () {
        formMsg.textContent = '';
        withOverride(function (extra) {
          var body = { quantity: parseFloat(useQty.value) };
          Object.assign(body, extra);
          return window.V2API.post('/purchase-orders/' + po.id + '/usages', body);
        }, function () { useQty.value = ''; loadDetail(po.id); })
          .catch(function (err) { formMsg.textContent = err.message; });
      });

      /* movements tables with void/restore */
      function movementTable(title, rows, kind, moneyKey) {
        detailMount.appendChild(C.el('h4', title));
        var mount = C.el('div');
        detailMount.appendChild(mount);
        C.DataTable({
          mount: mount,
          columns: [
            { key: 'id', label: '#' },
            { key: 'date', label: 'Date', format: function (v) { return v || '—'; } },
            { key: 'quantity', label: 'Qty' },
            { key: 'notes', label: 'Notes', format: function (v) { return v || '—'; } },
            { key: 'is_void', label: 'Status', format: function (v) { return v ? 'Voided' : 'Live'; } }
          ],
          rows: rows,
          emptyText: 'None recorded yet.',
          rowActions: [{
            label: 'Toggle void',
            onClick: function (row) {
              var path = '/' + kind + '/' + row.id + (row.is_void ? '/restore' : '/void');
              withOverride(function (extra) {
                return window.V2API.post(path, extra);
              }, function () { loadDetail(po.id); })
                .catch(function (err) { formMsg.textContent = err.message; });
            }
          }]
        });
      }
      movementTable('Deliveries', po.deliveries || [], 'deliveries');
      movementTable('Usages', po.usages || [], 'usages');

      var poBtn = C.el('button', po.is_void ? 'Restore order' : 'Void order',
                       po.is_void ? '' : 'secondary');
      poBtn.type = 'button';
      poBtn.addEventListener('click', function () {
        C.Dialog({
          title: po.is_void ? 'Restore this order?' : 'Void this order?',
          body: po.is_void
            ? 'The order and its supplier billing become live again.'
            : 'The order stops counting everywhere. Its deliveries/usages stay in history. This can be restored.',
          confirmLabel: po.is_void ? 'Restore' : 'Void order'
        }).then(function (yes) {
          if (!yes) return;
          var path = '/purchase-orders/' + po.id + (po.is_void ? '/restore' : '/void');
          window.V2API.post(path, {})
            .then(function () { loadDetail(po.id); loadList(); loadStock(); })
            .catch(function (err) { formMsg.textContent = err.message; });
        });
      });
      detailMount.appendChild(poBtn);

      detailMount.appendChild(C.el('h4', 'Chain (in sequence)'));
      var chainMount = C.el('div', 'Loading chain…');
      detailMount.appendChild(chainMount);
      window.V2API.get('/purchase-orders/' + po.id + '/chain')
        .then(function (payload) {
          C.clear(chainMount);
          C.StoryTimeline({
            mount: chainMount,
            events: payload.data.events,
            meta: payload.meta,
            emptyText: 'No chain events yet.'
          });
        })
        .catch(function (err) {
          C.clear(chainMount);
          chainMount.appendChild(C.el('p', err.message, 'error-text'));
        });
    }

    function loadDetail(id) {
      return window.V2API.get('/purchase-orders/' + id)
        .then(function (payload) { renderDetail(payload.data); })
        .catch(function (err) {
          C.clear(detailMount);
          detailMount.appendChild(C.el('p', err.message, 'error-text'));
        });
    }

    /* ---------- PO list ---------- */
    var listCard = card('Purchase orders');
    var search = C.el('input');
    search.type = 'search';
    search.placeholder = 'Search material, supplier, challan…';
    listCard.appendChild(search);
    var listMount = C.el('div');
    listCard.appendChild(listMount);
    view.appendChild(listCard);

    function loadList() {
      return window.V2API.list('/purchase-orders', { q: search.value.trim(), per_page: 25 })
        .then(function (payload) {
          C.DataTable({
            mount: listMount,
            columns: [
              { key: 'id', label: 'PO #' },
              { key: 'supplier', label: 'Supplier', format: function (v) { return v ? v.name : '—'; } },
              { key: 'material', label: 'Material', format: function (v) { return v ? v.name : '—'; } },
              { key: 'quantity', label: 'Ordered' },
              { key: 'unit_price', label: 'Rate', format: rs },
              { key: 'delivered_qty', label: 'Delivered' },
              { key: 'used_qty', label: 'Used' },
              { key: 'balance_qty', label: 'Balance' }
            ],
            rows: payload.data,
            meta: payload.meta,
            emptyText: 'No purchase orders match.',
            rowActions: [{ label: 'View', onClick: function (po) { loadDetail(po.id); } }]
          });
        })
        .catch(function (err) {
          C.clear(listMount);
          listMount.appendChild(C.el('p', err.message, 'error-text'));
        });
    }
    search.addEventListener('input', loadList);

    /* ---------- create PO ---------- */
    var createCard = card('New purchase order (scope picked once — chain inherits it)');
    var supMount = C.el('div');
    var matMount = C.el('div');
    var picked = { supplier_id: null, material_id: null };
    C.SearchPicker({
      mount: supMount, placeholder: 'Supplier…',
      load: function (q) {
        return window.V2API.list('/suppliers', { q: q, per_page: 8 }).then(function (p) {
          return p.data.map(function (s) { return { id: s.id, label: s.name }; });
        });
      },
      onSelect: function (item) { picked.supplier_id = item.id; }
    });
    C.SearchPicker({
      mount: matMount, placeholder: 'Material…',
      load: function (q) {
        return window.V2API.list('/materials', { q: q, per_page: 8 }).then(function (p) {
          return p.data.map(function (m) { return { id: m.id, label: m.name + ' (' + m.unit + ')' }; });
        });
      },
      onSelect: function (item) { picked.material_id = item.id; }
    });
    var projSel = C.el('select');
    projSel.appendChild(C.el('option', 'Project…'));
    var stageSel = C.el('select');
    stageSel.appendChild(C.el('option', 'Stage…'));
    var qtyIn = C.el('input'); qtyIn.type = 'number'; qtyIn.step = 'any'; qtyIn.placeholder = 'Quantity';
    var priceIn = C.el('input'); priceIn.type = 'number'; priceIn.step = 'any'; priceIn.placeholder = 'Rate (Rs)';
    var challanIn = C.el('input'); challanIn.type = 'text'; challanIn.placeholder = 'Challan no (optional)';
    var createBtn = C.el('button', 'Create order'); createBtn.type = 'button';
    var createMsg = C.el('span', null, 'error-text');
    var pickRow = C.el('div', null, 'row');
    [supMount, matMount, projSel, stageSel].forEach(function (n) { pickRow.appendChild(n); });
    createCard.appendChild(pickRow);
    var formRow = C.el('div', null, 'row');
    [qtyIn, priceIn, challanIn, createBtn, createMsg].forEach(function (n) { formRow.appendChild(n); });
    createCard.appendChild(formRow);
    view.appendChild(createCard);

    window.V2API.list('/projects', { per_page: 100 }).then(function (payload) {
      (payload.data || []).forEach(function (p) {
        var o = C.el('option', p.name + ' (' + p.code + ')');
        o.value = p.id;
        projSel.appendChild(o);
      });
    }).catch(function () {});
    projSel.addEventListener('change', function () {
      C.clear(stageSel);
      stageSel.appendChild(C.el('option', 'Stage…'));
      if (!projSel.value) return;
      window.V2API.get('/projects/' + projSel.value).then(function (payload) {
        (payload.data.stages || []).forEach(function (s) {
          var o = C.el('option', s.name);
          o.value = s.id;
          stageSel.appendChild(o);
        });
      }).catch(function () {});
    });
    createBtn.addEventListener('click', function () {
      createMsg.textContent = '';
      window.V2API.post('/purchase-orders', {
        supplier_id: picked.supplier_id,
        material_id: picked.material_id,
        project_id: projSel.value ? Number(projSel.value) : null,
        stage_id: stageSel.value ? Number(stageSel.value) : null,
        quantity: parseFloat(qtyIn.value),
        unit_price: parseFloat(priceIn.value),
        challan_no: challanIn.value.trim() || undefined
      }).then(function (payload) {
        renderDetail(payload.data);
        loadList();
        loadStock();
      }).catch(function (err) { createMsg.textContent = err.message; });
    });

    /* ---------- stock balances ---------- */
    var stockCard = card('Stock balances by scope (projections)');
    var stockMount = C.el('div');
    stockCard.appendChild(stockMount);
    view.appendChild(stockCard);

    function loadStock() {
      return window.V2API.list('/stock', { per_page: 100 })
        .then(function (payload) {
          C.DataTable({
            mount: stockMount,
            columns: [
              { key: 'po_label', label: 'PO' },
              { key: 'material_name', label: 'Material' },
              { key: 'project_name', label: 'Project', format: function (v) { return v || '—'; } },
              { key: 'stage_name', label: 'Stage', format: function (v) { return v || '—'; } },
              { key: 'delivered', label: 'Delivered' },
              { key: 'used', label: 'Used' },
              { key: 'balance', label: 'Balance', format: function (v, row) { return row.negative ? v + ' ⚠' : v; } }
            ],
            rows: payload.data,
            meta: payload.meta,
            emptyText: 'No stock movements yet.'
          });
        })
        .catch(function (err) {
          C.clear(stockMount);
          stockMount.appendChild(C.el('p', err.message, 'error-text'));
        });
    }

    loadList();
    loadStock();
  }

  function mountMoney(view) {
    C.clear(view);

    /* ---- Record (kind-first) ------------------------------------- */
    var kinds = [
      ['money_in', 'Money in'], ['money_out', 'Money out'],
      ['expense', 'Expense'], ['transfer', 'Transfer'],
      ['supplier_payment', 'Pay supplier'],
      ['subcontractor_payment', 'Pay subcontractor'],
      ['worker_payment', 'Pay worker'],
      ['client_receipt', 'Client receipt'],
      ['loan_taken', 'Loan taken'], ['loan_given', 'Loan given'],
      ['loan_repay', 'Repay loan'], ['loan_recover', 'Recover loan']
    ];
    var kind = 'money_in';

    var data = { accounts: [], categories: [], subcontractors: [],
                 workers: [], pending: null };
    var selected = { subcontractor_id: null, worker_id: null,
                     supplier_id: null, project_id: null };

    var recordCard = card('Record money — pick what happened, then one form');
    var chipRow = C.el('div', null, 'chip-row');
    var kindButtons = {};
    kinds.forEach(function (pair) {
      var btn = C.el('button', pair[1]);
      btn.type = 'button';
      btn.classList.add('chip');
      btn.addEventListener('click', function () {
        kind = pair[0];
        refreshKind();
      });
      kindButtons[pair[0]] = btn;
      chipRow.appendChild(btn);
    });
    recordCard.appendChild(chipRow);

    var fields = {};
    function field(label, input) {
      var wrap = C.el('label', null, 'field');
      wrap.appendChild(C.el('span', label));
      wrap.appendChild(input);
      wrap.classList.add('hide-field');
      return wrap;
    }
    var suggestions = C.el('div', null, 'suggest-row');

    function numInput(placeholder) {
      var inp = C.el('input');
      inp.type = 'number'; inp.min = '0'; inp.step = '0.01';
      inp.placeholder = placeholder || '';
      return inp;
    }
    function textInput(placeholder) {
      var inp = C.el('input'); inp.type = 'text';
      inp.placeholder = placeholder || '';
      return inp;
    }
    function selectInput() {
      var sel = C.el('select'); return sel;
    }

    fields.amount = field('Amount (Rs)', numInput('0.00'));
    fields.account = field('Account', selectInput());
    fields.destination = field('To account (transfer)', selectInput());
    fields.category = field('Category', selectInput());
    fields.party = field('Party name', textInput('Who?'));
    fields.supplier = field('Supplier', selectInput());
    fields.subcontractor = field('Subcontractor', selectInput());
    fields.worker = field('Worker', selectInput());
    fields.project = field('Project', selectInput());
    fields.note = field('Note (optional)', textInput(''));
    Object.keys(fields).forEach(function (k) { recordCard.appendChild(fields[k]); });
    recordCard.appendChild(suggestions);

    var statusLine = C.el('p', null, 'status-line');
    recordCard.appendChild(statusLine);
    var submitBtn = C.el('button', 'Record');
    submitBtn.type = 'button';
    recordCard.appendChild(submitBtn);
    view.appendChild(recordCard);

    function show(key, on) {
      fields[key].classList.toggle('hide-field', !on);
    }
    function fillSelect(sel, rows, labelFn, valueFn) {
      C.clear(sel);
      rows.forEach(function (r) {
        var opt = C.el('option', labelFn(r));
        opt.value = valueFn ? valueFn(r) : r.id;
        sel.appendChild(opt);
      });
    }
    function filled(kindKey) {
      show('amount', true); show('account', true); show('note', true);
      show('destination', kindKey === 'transfer');
      show('category', ['money_out', 'expense', 'money_in',
                        'client_receipt'].indexOf(kindKey) >= 0);
      show('party', ['money_out', 'expense', 'money_in',
                     'loan_taken', 'loan_given', 'loan_repay',
                     'loan_recover'].indexOf(kindKey) >= 0);
      show('supplier', kindKey === 'supplier_payment');
      show('subcontractor', kindKey === 'subcontractor_payment');
      show('worker', kindKey === 'worker_payment');
      show('project', kindKey === 'client_receipt');
      C.clear(suggestions);
      if (kindKey === 'client_receipt') {
        var cats = (data.categories || []).filter(function (c) {
          return c.is_project_receipt;
        });
        fillSelect(fields.category.querySelector('select'), cats,
                   function (c) { return c.name; });
        if (cats.length) {
          statusLine.textContent = 'Receipt categories flagged on the server: '
            + cats.map(function (c) { return c.name; }).join(', ');
        } else {
          statusLine.textContent =
            'No is_project_receipt category exists yet — flag one in the current app first.';
        }
      }
      if (kindKey === 'supplier_payment' && data.pending) {
        renderSuggestions('suppliers', 'supplier_payment',
                          function (r) { return r.id; }, 'supplier_id');
      }
      if (kindKey === 'subcontractor_payment' && data.pending) {
        renderSuggestions('subcontractors', 'subcontractor_payment',
                          function (r) { return r.id; }, 'subcontractor_id');
      }
      if (kindKey === 'worker_payment' && data.pending) {
        renderSuggestions('workers', 'worker_payment',
                          function (r) { return r.id; }, 'worker_id');
      }
      Object.keys(kindButtons).forEach(function (k) {
        kindButtons[k].classList.toggle('active', k === kindKey);
      });
    }
    function renderSuggestions(listKey, forKind, idFn, idField) {
      var rows = (data.pending || {})[listKey] || [];
      if (!rows.length) return;
      var label = C.el('span', 'Pending — click to pre-fill:');
      suggestions.appendChild(label);
      rows.slice(0, 8).forEach(function (r) {
        var btn = C.el('button',
          r.name + ' — Rs ' + (r.payable_minor / 100).toFixed(2) + ' due');
        btn.type = 'button'; btn.classList.add('chip');
        btn.addEventListener('click', function () {
          setSelected(idField, idFn(r));
          fields.amount.querySelector('input').value =
            (r.payable_minor / 100).toFixed(2);
          statusLine.textContent =
            'Pre-filled from pending. Posting settles it once — a second '
            + 'payment of the same payable will be refused by the engine.';
        });
        suggestions.appendChild(btn);
      });
    }
    function setSelected(fieldName, value) {
      selected[fieldName] = value;
    }

    function loadPickers() {
      return Promise.all([
        window.V2API.get('/money/accounts'),
        window.V2API.get('/money/categories'),
        window.V2API.get('/money/subcontractors'),
        window.V2API.get('/money/workers'),
        window.V2API.get('/money/pending'),
        window.V2API.get('/suppliers?per_page=100'),
        window.V2API.get('/projects?per_page=100')
      ]).then(function (results) {
        data.accounts = (results[0] && results[0].data) || [];
        data.categories = (results[1] && results[1].data) || [];
        data.subcontractors = (results[2] && results[2].data) || [];
        data.workers = (results[3] && results[3].data) || [];
        data.pending = (results[4] && results[4].data) || {};
        fillSelect(fields.account.querySelector('select'), data.accounts,
                   function (a) { return a.name; });
        fillSelect(fields.destination.querySelector('select'), data.accounts,
                   function (a) { return a.name; });
        var outCats = data.categories.filter(function (c) {
          return c.direction !== 'in';
        });
        fillSelect(fields.category.querySelector('select'), outCats,
                   function (c) { return c.name; });
        fillSelect(fields.subcontractor.querySelector('select'),
                   data.subcontractors,
                   function (s) { return s.name; });
        fillSelect(fields.worker.querySelector('select'), data.workers,
                   function (w) { return w.name; });
        var supplierRows = (results[5] && results[5].data) || [];
        fillSelect(fields.supplier.querySelector('select'), supplierRows,
                   function (s2) { return s2.name; });
        var projectRows = (results[6] && results[6].data) || [];
        data.projects = projectRows;
        fillSelect(fields.project.querySelector('select'), projectRows,
                   function (p) { return p.name; });
        filled(kind);
      }).catch(function (e) {
        statusLine.textContent = 'Could not load pickers: ' + e.message;
      });
    }

    submitBtn.addEventListener('click', function () {
      var amountVal = parseFloat(fields.amount.querySelector('input').value);
      if (!amountVal || amountVal <= 0) {
        statusLine.textContent = 'Enter an amount first.';
        return;
      }
      var payload = {
        kind: kind,
        amount_minor: Math.round(amountVal * 100),
        account_id: parseInt(fields.account.querySelector('select').value, 10),
        note: fields.note.querySelector('input').value.trim() || undefined,
        idempotency_key: 'v2-' + Date.now() + '-' +
          Math.random().toString(36).slice(2, 10)
      };
      var catSel = fields.category.querySelector('select');
      if (catSel && catSel.value) {
        if (kind === 'client_receipt') {
          payload.category_id = parseInt(catSel.value, 10);
        } else {
          payload.category_id = parseInt(catSel.value, 10);
          payload.category_name = catSel.options[catSel.selectedIndex].text;
        }
      }
      if (kind === 'transfer') {
        payload.destination_account_id =
          parseInt(fields.destination.querySelector('select').value, 10);
      }
      if (kind === 'supplier_payment') {
        payload.supplier_id = selected.supplier_id
          || parseInt(fields.supplier.querySelector('select').value, 10);
      }
      if (kind === 'subcontractor_payment') {
        payload.subcontractor_id = selected.subcontractor_id
          || parseInt(fields.subcontractor.querySelector('select').value, 10);
      }
      if (kind === 'worker_payment') {
        payload.worker_id = selected.worker_id
          || parseInt(fields.worker.querySelector('select').value, 10);
      }
      if (kind === 'client_receipt') {
        payload.project_id = selected.project_id
          || parseInt(fields.project.querySelector('select').value, 10);
      }
      var partyVal = fields.party.querySelector('input').value.trim();
      if (partyVal) payload.party_name = partyVal;
      submitBtn.disabled = true;
      window.V2API.post('/money/entries', payload).then(function (res) {
        var entry = (res && res.data) || {};
        submitBtn.disabled = false;
        statusLine.textContent = entry.replayed
          ? 'Already posted once (idempotent) — nothing doubled. Entry #'
            + entry.id
          : 'Posted. Entry #' + entry.id + ' · Rs '
            + (entry.amount_minor / 100).toFixed(2);
        loadJournal();
      }).catch(function (e) {
        submitBtn.disabled = false;
        statusLine.textContent = 'Refused: ' + (e.message || e);
      });
    });

    /* ---- Journal -------------------------------------------------- */
    var journalCard = card('Journal — recent entries (live)');
    var journalTable = C.el('div');
    journalCard.appendChild(journalTable);
    view.appendChild(journalCard);

    function loadJournal() {
      window.V2API.get('/money/entries?per_page=25').then(function (rows) {
        rows = (rows && rows.data) || [];
        C.clear(journalTable);
        if (!rows || !rows.length) {
          journalTable.appendChild(C.el('p', 'No entries yet.'));
          return;
        }
        C.DataTable({
          mount: journalTable,
          columns: [
            { key: 'date', label: 'Date' },
            { key: 'direction', label: 'Kind' },
            { key: 'party_name', label: 'Party' },
            { key: 'category_name', label: 'Category' },
            { key: 'amount_minor', label: 'Amount (Rs)',
              format: function (v) { return (Number(v || 0) / 100).toFixed(2); } },
            { key: 'note', label: 'Note' }
          ],
          rows: rows
        });
      }).catch(function (e) {
        journalTable.appendChild(C.el('p', 'Journal unavailable: ' + e.message));
      });
    }

    loadPickers();
    loadJournal();
  }

  function mountToday(view) {
    C.clear(view);
    var rs = function (minor) {
      return 'Rs ' + (Number(minor || 0) / 100).toLocaleString('en-PK');
    };

    /* ---- Global search: "where is this record?" ------------------- */
    var searchCard = card('Find a record — search everything');
    var searchBox = C.el('input');
    searchBox.type = 'search';
    searchBox.placeholder = 'PO #, material, supplier, project, amount, date…';
    searchBox.style.minWidth = '320px';
    searchCard.appendChild(searchBox);
    var searchResults = C.el('div');
    searchCard.appendChild(searchResults);
    view.appendChild(searchCard);

    var searchTimer = null;
    searchBox.addEventListener('input', function () {
      if (searchTimer) clearTimeout(searchTimer);
      var q = searchBox.value.trim();
      searchTimer = setTimeout(function () { runSearch(q); }, 300);
    });

    function runSearch(q) {
      C.clear(searchResults);
      if (!q) return;
      window.V2API.get('/search?q=' + encodeURIComponent(q)).then(function (res) {
        var groups = (res && res.data && res.data.groups) || [];
        if (!groups.length) {
          searchResults.appendChild(C.el('p', 'Nothing found for "' + q + '".'));
          return;
        }
        groups.forEach(function (g) {
          var head = C.el('h3', g.label + ' (' + g.total + ')');
          searchResults.appendChild(head);
          var list = C.el('ul', null, 'story-list');
          (g.results || []).forEach(function (r) {
            var li = C.el('li');
            var a = C.el('a', r.title);
            a.href = r.url;
            li.appendChild(a);
            if (r.detail) li.appendChild(C.el('span', r.detail, 'story-detail'));
            list.appendChild(li);
          });
          searchResults.appendChild(list);
        });
      }).catch(function (e) {
        searchResults.appendChild(C.el('p', 'Search unavailable: ' + e.message));
      });
    }

    /* ---- Happened today ------------------------------------------- */
    var happenedCard = card('Happened today');
    var happenedMount = C.el('div', 'Loading…');
    happenedCard.appendChild(happenedMount);
    view.appendChild(happenedCard);

    /* ---- Needs attention ------------------------------------------ */
    var attentionCard = card('Needs attention');
    var attentionMount = C.el('div', 'Loading…');
    attentionCard.appendChild(attentionMount);
    view.appendChild(attentionCard);

    function renderRows(mount, rows, emptyText) {
      C.clear(mount);
      if (!rows || !rows.length) {
        mount.appendChild(C.el('p', emptyText));
        return;
      }
      var list = C.el('ul', null, 'story-list');
      rows.forEach(function (r) {
        var li = C.el('li');
        if (r.url) {
          var a = C.el('a', r.title);
          a.href = r.url;
          li.appendChild(a);
        } else {
          li.appendChild(C.el('span', r.title));
        }
        if (r.detail) li.appendChild(C.el('span', r.detail, 'story-detail'));
        list.appendChild(li);
      });
      mount.appendChild(list);
    }

    window.V2API.get('/today').then(function (data) {
      data = (data && data.data) || {};
      C.clear(happenedMount);
      var happened = data.happened || {};
      [
        ['Purchases', happened.purchases],
        ['Deliveries', happened.deliveries],
        ['Usages', happened.usages]
      ].forEach(function (pair) {
        var section = pair[1] || {};
        var head = C.el('h3', pair[0] + ' (' + (section.count || 0) + ')');
        happenedMount.appendChild(head);
        var rowsMount = C.el('div');
        happenedMount.appendChild(rowsMount);
        renderRows(rowsMount, section.rows, 'Nothing today.');
      });
      var money = happened.money || {};
      var moneyHead = C.el('h3',
        'Money (' + (money.count || 0) + ') — in ' + rs(money.in_minor)
        + ' · out ' + rs(money.out_minor));
      happenedMount.appendChild(moneyHead);
      var moneyMount = C.el('div');
      happenedMount.appendChild(moneyMount);
      renderRows(moneyMount, money.rows, 'No money moved today.');

      var attention = data.attention || {};
      C.clear(attentionMount);
      [
        ['Still to be delivered', attention.pending_deliveries, 'value_minor'],
        ['Delivered but unused stock', attention.unused_stock, 'value_minor'],
        ['Unpaid suppliers', attention.unpaid_suppliers, 'value_minor'],
        ['Loans due', attention.loans_due, null]
      ].forEach(function (triple) {
        var section = triple[1];
        if (!section || !section.count) return;
        var suffix = triple[2]
          ? ' — ' + rs(section[triple[2]]) + ' at stake'
          : '';
        var head = C.el('h3', triple[0] + ' (' + section.count + ')' + suffix);
        attentionMount.appendChild(head);
        var rowsMount = C.el('div');
        attentionMount.appendChild(rowsMount);
        renderRows(rowsMount, section.rows, '');
      });
      if (!attentionMount.children.length) {
        attentionMount.appendChild(C.el('p', 'Nothing needs attention.'));
      }
    }).catch(function (e) {
      happenedMount.textContent = 'Today unavailable: ' + e.message;
      attentionMount.textContent = 'Today unavailable: ' + e.message;
    });
  }

  function mountReports(view) {
    C.clear(view);
    var rs = function (minor) {
      return 'Rs ' + (Number(minor || 0) / 100).toLocaleString('en-PK');
    };

    /* ---- Reconciliation ------------------------------------------- */
    var reconCard = card('Reconciliation — Purchased / Delivered / Used / Paid gaps');
    var reconStatus = C.el('p', null, 'status-line no-print');
    var reconMount = C.el('div', 'Loading…');
    reconCard.appendChild(reconStatus);
    reconCard.appendChild(reconMount);
    view.appendChild(reconCard);

    var exportRow = C.el('div', null, 'row no-print');
    [['/reports/reconciliation?format=csv', 'Download reconciliation (CSV)'],
     ['/reports/reconciliation?format=xlsx', 'Download reconciliation (XLSX)']
    ].forEach(function (pair) {
      var a = C.el('a', pair[1]);
      a.href = '/api/v1' + pair[0];
      exportRow.appendChild(a);
    });
    reconCard.appendChild(exportRow);

    window.V2API.get('/reports/reconciliation?per_page=100').then(function (data) {
      data = (data && data.data) || {};
      var totals = data.totals || {};
      reconStatus.textContent =
        'Purchased ' + rs(totals.purchased_minor)
        + ' · Delivered ' + rs(totals.delivered_value_minor)
        + ' · Used ' + rs(totals.used_cost_minor)
        + ' · Still to come ' + rs(totals.remaining_value_minor)
        + ' · Delivered-unused ' + rs(totals.unused_value_minor);
      C.clear(reconMount);
      if (!data.lines || !data.lines.length) {
        reconMount.appendChild(C.el('p', 'No purchase orders in scope.'));
        return;
      }
      C.DataTable({
        mount: reconMount,
        columns: [
          { key: 'po_id', label: 'PO', format: function (v) { return '#' + v; } },
          { key: 'material_name', label: 'Material' },
          { key: 'supplier_name', label: 'Supplier' },
          { key: 'purchased_minor', label: 'Purchased',
            format: function (v) { return rs(v); } },
          { key: 'delivered_value_minor', label: 'Delivered',
            format: function (v) { return rs(v); } },
          { key: 'used_cost_minor', label: 'Used',
            format: function (v) { return rs(v); } },
          { key: 'remaining_value_minor', label: 'To come',
            format: function (v) { return rs(v); } },
          { key: 'unused_value_minor', label: 'Unused',
            format: function (v) { return rs(v); } },
          { key: 'gaps', label: 'Gap',
            format: function (v) {
              return (v || []).map(function (g) {
                return g.replace(/_/g, ' ');
              }).join(', ');
            } }
        ],
        rows: data.lines
      });
      var suppliers = data.suppliers || [];
      if (suppliers.length) {
        var head = C.el('h3', 'Suppliers — purchased vs billed vs paid');
        reconMount.appendChild(head);
        var supMount = C.el('div');
        reconMount.appendChild(supMount);
        C.DataTable({
          mount: supMount,
          columns: [
            { key: 'supplier_name', label: 'Supplier' },
            { key: 'purchased_minor', label: 'Purchased',
              format: function (v) { return rs(v); } },
            { key: 'billed_minor', label: 'Billed (ledger)',
              format: function (v) { return rs(v); } },
            { key: 'paid_minor', label: 'Paid',
              format: function (v) { return rs(v); } },
            { key: 'payable_minor', label: 'Still payable',
              format: function (v) { return rs(v); } },
            { key: 'advance_minor', label: 'Advance with us',
              format: function (v) { return rs(v); } }
          ],
          rows: suppliers
        });
      }
    }).catch(function (e) {
      reconMount.textContent = 'Reconciliation unavailable: ' + e.message;
    });

    /* ---- Supplier statement ---------------------------------------- */
    var supCard = card('Supplier statement');
    var supSelect = C.el('select');
    var supBtn = C.el('button', 'Show statement');
    supBtn.type = 'button';
    var supMount = C.el('div');
    supCard.appendChild(supSelect);
    supCard.appendChild(supBtn);
    supCard.appendChild(supMount);
    view.appendChild(supCard);

    window.V2API.get('/suppliers?per_page=100').then(function (res) {
      var rows = (res && res.data) || [];
      rows.forEach(function (s) {
        var opt = C.el('option', s.name);
        opt.value = s.id;
        supSelect.appendChild(opt);
      });
    });

    supBtn.addEventListener('click', function () {
      var sid = supSelect.value;
      if (!sid) return;
      window.V2API.get('/reports/statements/supplier/' + sid).then(function (data) {
        data = (data && data.data) || {};
        C.clear(supMount);
        var totals = data.totals || {};
        supMount.appendChild(C.el('p',
          'Billed ' + rs(totals.billed_minor) + ' · Paid '
          + rs(totals.paid_minor) + ' · Balance '
          + rs(totals.balance_minor) + ' (positive = we owe them)'));
        if (!data.lines || !data.lines.length) {
          supMount.appendChild(C.el('p', 'No ledger entries.'));
          return;
        }
        C.DataTable({
          mount: supMount,
          columns: [
            { key: 'date', label: 'Date' },
            { key: 'direction', label: 'Debit / Credit' },
            { key: 'amount_minor', label: 'Amount',
              format: function (v) { return rs(v); } },
            { key: 'running_balance_minor', label: 'Running balance',
              format: function (v) { return rs(v); } },
            { key: 'note', label: 'Note' }
          ],
          rows: data.lines
        });
        var dl = C.el('a', 'Download CSV');
        dl.href = '/api/v1/reports/statements/supplier/' + sid + '?format=csv';
        supMount.appendChild(dl);
      }).catch(function (e) {
        supMount.textContent = 'Statement unavailable: ' + e.message;
      });
    });

    /* ---- Project statement ----------------------------------------- */
    var projCard = card('Project statement');
    var projSelect = C.el('select');
    var projBtn = C.el('button', 'Show statement');
    projBtn.type = 'button';
    var projMount = C.el('div');
    projCard.appendChild(projSelect);
    projCard.appendChild(projBtn);
    projCard.appendChild(projMount);
    view.appendChild(projCard);

    window.V2API.get('/projects?per_page=100').then(function (res) {
      var rows = (res && res.data) || [];
      rows.forEach(function (p) {
        var opt = C.el('option', p.name);
        opt.value = p.id;
        projSelect.appendChild(opt);
      });
    });

    projBtn.addEventListener('click', function () {
      var pid = projSelect.value;
      if (!pid) return;
      window.V2API.get('/reports/statements/project/' + pid).then(function (data) {
        data = (data && data.data) || {};
        C.clear(projMount);
        var t = data.totals || {};
        projMount.appendChild(C.el('p',
          'Purchased ' + rs(t.purchased_minor) + ' · Delivered '
          + rs(t.delivered_minor) + ' · Used ' + rs(t.used_minor)
          + ' · Received ' + rs(t.received_minor) + ' · Expenses '
          + rs(t.expenses_minor) + ' · Subcontract ' + rs(t.subcontract_minor)));
        if (!data.lines || !data.lines.length) {
          projMount.appendChild(C.el('p', 'No entries yet.'));
          return;
        }
        C.DataTable({
          mount: projMount,
          columns: [
            { key: 'date', label: 'Date' },
            { key: 'kind', label: 'Kind' },
            { key: 'title', label: 'Detail' },
            { key: 'amount_minor', label: 'Amount',
              format: function (v) { return rs(v); } }
          ],
          rows: data.lines
        });
        var dl = C.el('a', 'Download CSV');
        dl.href = '/api/v1/reports/statements/project/' + pid + '?format=csv';
        projMount.appendChild(dl);
      }).catch(function (e) {
        projMount.textContent = 'Statement unavailable: ' + e.message;
      });
    });
  }

  function mountAccounts(view) {
    C.clear(view);
    var rs = function (minor) {
      return 'Rs ' + (Number(minor || 0) / 100).toLocaleString('en-PK');
    };

    var state = { tree: {}, channels: [], rows: [], editingId: null };

    /* ---- Your accounts ---------------------------------------------- */
    var listCard = card('Your accounts — cash, bank and company accounts you made');
    var listMount = C.el('div', 'Loading…');
    listCard.appendChild(listMount);
    view.appendChild(listCard);

    function loadAccounts() {
      return window.V2API.get('/money/accounts?include_void=1').then(function (rows) {
        state.rows = (rows && rows.data) || [];
        C.clear(listMount);
        C.DataTable({
          mount: listMount,
          columns: [
            { key: 'name', label: 'Name',
              format: function (v, r) { return r.is_void ? v + ' (voided)' : v; } },
            { key: 'category', label: 'Category',
              format: function (v, r) {
                return [r.category, r.subcategory, r.account_class_type]
                  .filter(Boolean).join(' › ');
              } },
            { key: 'channel', label: 'Channel' },
            { key: 'bank_name', label: 'Bank',
              format: function (v, r) {
                if (!v && !r.account_number_last4) return '—';
                return (v || '') + (r.account_number_last4
                  ? ' ····' + r.account_number_last4 : '');
              } },
            { key: 'balance_minor', label: 'Balance',
              format: function (v) { return rs(v); } }
          ],
          rows: state.rows,
          rowActions: [
            { label: 'Edit', onClick: function (r) { startEdit(r); } },
            { label: 'Void', onClick: function (r) {
                setStatus('Voiding ' + r.name + '…');
                window.V2API.post('/money/accounts/' + r.id + '/void', {})
                  .then(function () { setStatus('Voided. History is kept; '
                    + 'restore brings it back.'); loadAccounts(); })
                  .catch(function (e) { setStatus('Refused: ' + e.message); });
              } },
            { label: 'Restore', onClick: function (r) {
                window.V2API.post('/money/accounts/' + r.id + '/restore', {})
                  .then(function () { setStatus('Restored ' + r.name + '.');
                    loadAccounts(); })
                  .catch(function (e) { setStatus('Refused: ' + e.message); });
              } }
          ],
          emptyText: 'No accounts yet — add your Cash in Hand or Bank account below.'
        });
      }).catch(function (e) {
        listMount.textContent = 'Accounts unavailable: ' + e.message;
      });
    }

    /* ---- Add / edit form -------------------------------------------- */
    var formCard = card('Add an account (or edit one from the list)');
    var statusLine = C.el('p', null, 'status-line');
    function setStatus(text) { statusLine.textContent = text; }

    function field(label, input) {
      var wrap = C.el('label', null, 'field');
      wrap.appendChild(C.el('span', label));
      wrap.appendChild(input);
      return wrap;
    }
    var nameIn = C.el('input'); nameIn.type = 'text';
    nameIn.placeholder = 'e.g. Cash in Hand, Meezan Bank (Current)';
    var catSel = C.el('select');
    var subSel = C.el('select');
    var leafSel = C.el('select');
    var chanSel = C.el('select');
    var openingIn = C.el('input'); openingIn.type = 'number';
    openingIn.min = '0'; openingIn.step = '0.01';
    openingIn.placeholder = '0.00';
    var bankNameIn = C.el('input'); bankNameIn.type = 'text';
    bankNameIn.placeholder = 'Bank name';
    var bankNumIn = C.el('input'); bankNumIn.type = 'text';
    bankNumIn.placeholder = 'Account number';
    var bankWrap = field('Bank name + account number', bankNameIn);
    var bankNumWrap = field('', bankNumIn);

    [field('Account name', nameIn), field('Category', catSel),
     field('Subcategory', subSel), field('Account type', leafSel),
     field('Channel', chanSel), field('Opening balance (Rs)', openingIn),
     bankWrap, bankNumWrap].forEach(function (w) { formCard.appendChild(w); });

    var submitBtn = C.el('button', 'Add account');
    submitBtn.type = 'button';
    var cancelBtn = C.el('button', 'Cancel edit', 'secondary');
    cancelBtn.type = 'button';
    cancelBtn.style.display = 'none';
    formCard.appendChild(submitBtn);
    formCard.appendChild(cancelBtn);
    formCard.appendChild(statusLine);
    view.appendChild(formCard);

    function fillSelect(sel, values, selected) {
      C.clear(sel);
      values.forEach(function (v) {
        var opt = C.el('option', (v.label || v));
        opt.value = (v.value !== undefined ? v.value : v);
        sel.appendChild(opt);
      });
      if (selected) sel.value = selected;
    }
    function leafNode() {
      var cat = state.tree[catSel.value];
      if (!cat) return null;
      var sub = cat.subcategories[subSel.value];
      if (!sub) return null;
      return sub.account_types[leafSel.value] || null;
    }
    function refreshSub() {
      var cat = state.tree[catSel.value];
      var subs = cat ? Object.keys(cat.subcategories).map(function (k) {
        return { value: k, label: cat.subcategories[k].label || k };
      }) : [];
      fillSelect(subSel, subs);
      refreshLeaf();
    }
    function refreshLeaf() {
      var cat = state.tree[catSel.value];
      var sub = cat && cat.subcategories[subSel.value];
      var leaves = sub ? Object.keys(sub.account_types) : [];
      fillSelect(leafSel, leaves);
      refreshChannel();
    }
    function refreshChannel() {
      var leaf = leafNode();
      var chans = leaf ? (leaf.channels || []) : state.channels;
      fillSelect(chanSel, chans, leaf ? leaf.default_channel : null);
      var isBank = chanSel.value === 'bank';
      bankWrap.classList.toggle('hide-field', !isBank);
      bankNumWrap.classList.toggle('hide-field', !isBank);
    }
    catSel.addEventListener('change', refreshSub);
    subSel.addEventListener('change', refreshLeaf);
    leafSel.addEventListener('change', refreshChannel);
    chanSel.addEventListener('change', refreshChannel);

    function startEdit(row) {
      state.editingId = row.id;
      nameIn.value = row.name || '';
      bankNameIn.value = row.bank_name || '';
      bankNumIn.value = '';
      openingIn.value = '';
      if (row.category && state.tree[row.category]) {
        catSel.value = row.category; refreshSub();
        if (row.subcategory) { subSel.value = row.subcategory; refreshLeaf(); }
        if (row.account_class_type) {
          leafSel.value = row.account_class_type; refreshChannel();
        }
      }
      if (row.channel) { chanSel.value = row.channel; refreshChannel(); }
      submitBtn.textContent = 'Save changes';
      cancelBtn.style.display = '';
      setStatus('Editing "' + row.name + '". Opening balance cannot be '
        + 'changed here — it is set when the account is made.');
      window.scrollTo(0, document.body.scrollHeight);
    }
    function stopEdit() {
      state.editingId = null;
      nameIn.value = ''; bankNameIn.value = ''; bankNumIn.value = '';
      openingIn.value = '';
      submitBtn.textContent = 'Add account';
      cancelBtn.style.display = 'none';
    }
    cancelBtn.addEventListener('click', function () {
      stopEdit(); setStatus('');
    });

    submitBtn.addEventListener('click', function () {
      var name = nameIn.value.trim();
      if (!name) { setStatus('Give the account a name first.'); return; }
      var payload = {
        name: name,
        category: catSel.value,
        subcategory: subSel.value,
        account_class_type: leafSel.value,
        channel: chanSel.value,
        bank_name: bankNameIn.value.trim() || undefined,
        account_number: bankNumIn.value.trim() || undefined
      };
      var editing = state.editingId;
      if (!editing) {
        var opening = parseFloat(openingIn.value);
        if (opening > 0 || openingIn.value !== '') {
          if (isNaN(opening) || opening < 0) {
            setStatus('Opening balance must be 0 or more.');
            return;
          }
          payload.opening_balance_minor = Math.round(opening * 100);
        }
      }
      submitBtn.disabled = true;
      var done = function () {
        submitBtn.disabled = false;
        stopEdit();
        if (editing) { setStatus('Saved.'); } else { setStatus('Account added.'); }
        loadAccounts();
      };
      var fail = function (e) {
        submitBtn.disabled = false;
        setStatus('Refused: ' + (e.message || e));
      };
      if (editing) {
        window.V2API.request('/money/accounts/' + editing,
          { method: 'PATCH', body: payload }).then(done).catch(fail);
      } else {
        window.V2API.post('/money/accounts', payload).then(done).catch(fail);
      }
    });

    /* ---- boot -------------------------------------------------------- */
    window.V2API.get('/money/account-categories').then(function (data) {
      data = (data && data.data) || {};
      state.tree = data.tree || {};
      state.channels = data.channels || [];
      fillSelect(catSel, Object.keys(state.tree).map(function (k) {
        return { value: k, label: state.tree[k].label || k };
      }));
      refreshSub();
    }).catch(function (e) {
      setStatus('Could not load categories: ' + e.message);
    });
    loadAccounts();
  }

  function mountEntries(view) {
    C.clear(view);
    var rs = function (minor) {
      return 'Rs ' + (Number(minor || 0) / 100).toLocaleString('en-PK');
    };
    var qtyFmt = function (v) {
      var n = Number(v || 0);
      return (Math.round(n * 100) / 100).toString();
    };

    /* ---- Filters --------------------------------------------------- */
    var filterCard = card('Search entries — combine filters, they work together (AND)');
    var controls = {};

    function labeledSelect(label, options) {
      var wrap = C.el('label', null, 'field');
      wrap.appendChild(C.el('span', label));
      var sel = C.el('select');
      options.forEach(function (pair) {
        var opt = C.el('option', pair[1]);
        opt.value = pair[0];
        sel.appendChild(opt);
      });
      wrap.appendChild(sel);
      filterCard.appendChild(wrap);
      return sel;
    }
    function labeledInput(label, type, placeholder) {
      var wrap = C.el('label', null, 'field');
      wrap.appendChild(C.el('span', label));
      var inp = C.el('input');
      inp.type = type;
      if (placeholder) inp.placeholder = placeholder;
      wrap.appendChild(inp);
      filterCard.appendChild(wrap);
      return inp;
    }
    function fillOptions(sel, rows, labelFn) {
      sel.innerHTML = '';
      var all = C.el('option', 'All');
      all.value = '';
      sel.appendChild(all);
      rows.forEach(function (r) {
        var opt = C.el('option', labelFn(r));
        opt.value = r.id;
        sel.appendChild(opt);
      });
    }
    function asRows(res) {
      if (res && Array.isArray(res.data)) return res.data;
      if (Array.isArray(res)) return res;
      if (res && res.items) return res.items;
      return [];
    }

    controls.type = labeledSelect('Type', [
      ['purchase', 'Purchases'], ['delivery', 'Deliveries'],
      ['usage', 'Usages'], ['all', 'All types']
    ]);
    controls.supplier = labeledSelect('Supplier', [['', 'All']]);
    controls.project = labeledSelect('Project', [['', 'All']]);
    controls.stage = labeledSelect('Stage', [['', 'All']]);
    controls.material = labeledSelect('Material', [['', 'All']]);
    controls.status = labeledSelect('Status', [
      ['live', 'Live only'], ['void', 'Voided only'], ['all', 'Live + voided']
    ]);
    controls.q = labeledInput('Search text', 'search',
      'Material, supplier or challan…');
    controls.from = labeledInput('Date from', 'date');
    controls.to = labeledInput('Date to', 'date');

    var btnRow = C.el('div', null, 'row no-print');
    var searchBtn = C.el('button', 'Search');
    searchBtn.type = 'button';
    var clearBtn = C.el('button', 'Clear all filters', 'secondary');
    clearBtn.type = 'button';
    var statusLine = C.el('span', null, 'status-line');
    btnRow.appendChild(searchBtn);
    btnRow.appendChild(clearBtn);
    btnRow.appendChild(statusLine);
    filterCard.appendChild(btnRow);
    view.appendChild(filterCard);

    window.V2API.get('/suppliers?per_page=100').then(function (res) {
      fillOptions(controls.supplier, asRows(res), function (s) { return s.name; });
    });
    window.V2API.get('/materials?per_page=100').then(function (res) {
      fillOptions(controls.material, asRows(res), function (m) { return m.name; });
    });
    window.V2API.get('/projects?per_page=100').then(function (res) {
      fillOptions(controls.project, asRows(res), function (p) { return p.name; });
    });
    controls.project.addEventListener('change', function () {
      fillOptions(controls.stage, [], function (s) { return s.name; });
      var pid = controls.project.value;
      if (!pid) return;
      window.V2API.get('/projects/' + pid).then(function (res) {
        var stages = (res && res.data && res.data.stages) || [];
        fillOptions(controls.stage, stages, function (s) { return s.name; });
      });
    });

    /* ---- Results (expandable rows) --------------------------------- */
    var resultCard = card('Entries');
    var resultMount = C.el('div', 'Pick filters and press Search.');
    var pager = C.el('div', null, 'row no-print');
    var prevBtn = C.el('button', '← Prev', 'secondary');
    var nextBtn = C.el('button', 'Next →', 'secondary');
    var pageInfo = C.el('span', null, 'meta-text');
    prevBtn.type = 'button'; nextBtn.type = 'button';
    pager.appendChild(prevBtn);
    pager.appendChild(nextBtn);
    pager.appendChild(pageInfo);
    resultCard.appendChild(resultMount);
    resultCard.appendChild(pager);
    view.appendChild(resultCard);

    var page = 1;
    var expandedCache = {};
    var expandedOpen = {};

    function currentParams() {
      var params = {
        type: controls.type.value,
        status: controls.status.value,
        page: page,
        per_page: 25
      };
      [['supplier', 'supplier_id'], ['project', 'project_id'],
       ['stage', 'stage_id'], ['material', 'material_id']
      ].forEach(function (pair) {
        if (controls[pair[0]].value) params[pair[1]] = controls[pair[0]].value;
      });
      var q = controls.q.value.trim();
      if (q) params.q = q;
      if (controls.from.value) params.date_from = controls.from.value;
      if (controls.to.value) params.date_to = controls.to.value;
      return params;
    }

    function detailRow(entry) {
      var tr = C.el('tr');
      var td = C.el('td');
      td.colSpan = 10;
      td.appendChild(C.el('span', 'Loading PO #' + entry.purchase_id + '…'));
      tr.appendChild(td);
      return { tr: tr, td: td };
    }

    function renderDetail(td, entry, po) {
      C.clear(td);
      var head = C.el('strong',
        'PO #' + po.id + ' — ordered ' + qtyFmt(po.quantity) + ' ' + (entry.unit || '')
        + ' × ' + rs(po.unit_price_minor) + ' = ' + rs(po.total_minor)
        + ' · delivered ' + qtyFmt(po.delivered_qty)
        + ' · used ' + qtyFmt(po.used_qty)
        + ' · balance ' + qtyFmt(po.balance_qty));
      td.appendChild(head);
      function miniTable(title, rows, cols) {
        td.appendChild(C.el('h4', title));
        if (!rows.length) {
          td.appendChild(C.el('p', 'None yet.'));
          return;
        }
        var t = C.el('table');
        var thead = C.el('thead');
        var hr = C.el('tr');
        cols.forEach(function (c) { hr.appendChild(C.el('th', c.label)); });
        thead.appendChild(hr);
        t.appendChild(thead);
        var tb = C.el('tbody');
        rows.forEach(function (r) {
          var tr = C.el('tr');
          cols.forEach(function (c) {
            tr.appendChild(C.el('td', c.render(r)));
          });
          tb.appendChild(tr);
        });
        t.appendChild(tb);
        td.appendChild(t);
      }
      miniTable('Deliveries received', po.deliveries || [], [
        { label: 'Date', render: function (r) { return r.date || '—'; } },
        { label: 'Qty', render: function (r) { return qtyFmt(r.quantity); } },
        { label: 'Person', render: function (r) { return r.delivery_person || '—'; } },
        { label: 'Note', render: function (r) {
            return (r.notes || '') + (r.is_void ? ' (voided)' : '');
          } }
      ]);
      miniTable('Usages (consumed)', po.usages || [], [
        { label: 'Date', render: function (r) { return r.date || '—'; } },
        { label: 'Qty', render: function (r) { return qtyFmt(r.quantity); } },
        { label: 'Cost', render: function (r) { return rs(r.cost_minor); } },
        { label: 'Note', render: function (r) {
            return (r.notes || '') + (r.is_void ? ' (voided)' : '');
          } }
      ]);
    }

    function renderResults(data) {
      var rows = (data && data.entries) || [];
      C.clear(resultMount);
      if (!rows.length) {
        resultMount.appendChild(C.el('p', 'No entries match these filters.'));
        return;
      }
      var table = C.el('table');
      var thead = C.el('thead');
      var hr = C.el('tr');
      ['', 'Date', 'Type', 'Supplier', 'Material', 'Project › Stage', 'Qty',
       'Rate', 'Amount', 'Challan / Status'].forEach(function (h) {
        hr.appendChild(C.el('th', h));
      });
      thead.appendChild(hr);
      table.appendChild(thead);
      var tbody = C.el('tbody');
      rows.forEach(function (entry) {
        var tr = C.el('tr');
        var toggle = C.el('button', expandedOpen[entry.purchase_id] ? '▾' : '▸',
          'secondary');
        toggle.type = 'button';
        var cellVals = [
          entry.date || '—', entry.type, entry.supplier_name || '—',
          entry.material_name + (entry.unit ? ' (' + entry.unit + ')' : ''),
          [entry.project_name, entry.stage_name].filter(Boolean).join(' › ') || '—',
          qtyFmt(entry.quantity), rs(entry.unit_price_minor), rs(entry.amount_minor),
          (entry.challan_no || '') + (entry.is_void ? ' · VOIDED' : '')
        ];
        var btnTd = C.el('td');
        btnTd.appendChild(toggle);
        tr.appendChild(btnTd);
        cellVals.forEach(function (v) { tr.appendChild(C.el('td', v)); });
        tbody.appendChild(tr);

        var holder = detailRow(entry);
        if (expandedOpen[entry.purchase_id]) {
          tbody.appendChild(holder.tr);
          fillDetail(holder.td, entry);
        }
        toggle.addEventListener('click', function () {
          if (expandedOpen[entry.purchase_id]) {
            expandedOpen[entry.purchase_id] = false;
            if (holder.tr.parentNode) holder.tr.parentNode.removeChild(holder.tr);
            toggle.textContent = '▸';
          } else {
            expandedOpen[entry.purchase_id] = true;
            tbody.appendChild(holder.tr);
            toggle.textContent = '▾';
            fillDetail(holder.td, entry);
          }
        });
      });
      table.appendChild(tbody);
      resultMount.appendChild(table);
    }

    function fillDetail(td, entry) {
      var pid = entry.purchase_id;
      if (expandedCache[pid]) {
        renderDetail(td, entry, expandedCache[pid]);
        return;
      }
      window.V2API.get('/purchase-orders/' + pid).then(function (po) {
        expandedCache[pid] = po;
        renderDetail(td, entry, po);
      }).catch(function (e) {
        td.textContent = 'Could not load PO #' + pid + ': ' + e.message;
      });
    }

    function runSearch() {
      var params = currentParams();
      var qs = Object.keys(params).map(function (k) {
        return encodeURIComponent(k) + '=' + encodeURIComponent(params[k]);
      }).join('&');
      window.V2API.get('/entries?' + qs).then(function (payload) {
        var data = (payload && payload.data) || {};
        var n = (data.entries || []).length;
        pageInfo.textContent = 'Page ' + page + (n >= 25 ? ' — press Next for more' : '');
        renderResults(data);
      }).catch(function (e) {
        statusLine.textContent = 'Search refused: ' + (e.message || e);
      });
    }

    searchBtn.addEventListener('click', function () {
      page = 1;
      statusLine.textContent = '';
      runSearch();
    });
    clearBtn.addEventListener('click', function () {
      controls.type.value = 'purchase';
      controls.status.value = 'live';
      ['supplier', 'project', 'stage', 'material'].forEach(function (k) {
        controls[k].value = '';
      });
      controls.q.value = '';
      controls.from.value = '';
      controls.to.value = '';
      page = 1;
      runSearch();
    });
    prevBtn.addEventListener('click', function () {
      if (page > 1) { page -= 1; runSearch(); }
    });
    nextBtn.addEventListener('click', function () {
      page += 1; runSearch();
    });


    runSearch();
  }

  var view = document.getElementById('v2-view');
  if (!view) return;
  var path = window.location.pathname;
  if (path.indexOf('/v2/demo') === 0) mountDemo(view);
  else if (path.indexOf('/v2/people') === 0) mountPeople(view);
  else if (path.indexOf('/v2/projects') === 0) mountProjects(view);
  else if (path.indexOf('/v2/materials') === 0) mountMaterials(view);
  else if (path.indexOf('/v2/stock') === 0) mountStock(view);
  else if (path.indexOf('/v2/entries') === 0) mountEntries(view);
  else if (path.indexOf('/v2/money') === 0) mountMoney(view);
  else if (path.indexOf('/v2/today') === 0) mountToday(view);
  else if (path.indexOf('/v2/reports') === 0) mountReports(view);
  else if (path.indexOf('/v2/accounts') === 0) mountAccounts(view);
  else mountShell(view);
})();
