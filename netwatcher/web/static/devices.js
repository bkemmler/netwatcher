// Device list: page size, column chooser, edit mode. External file because the CSP forbids inline scripts.
(function() {
  var pageSize = document.getElementById('page-size');
  if (pageSize) pageSize.addEventListener('change', function() {
    var url = new URL(window.location.href);
    url.searchParams.set('page_size', this.value);
    url.searchParams.set('page', '1');
    window.location.href = url.toString();
  });

  var STORAGE_KEY = 'netwatcher-columns';
  var colState = {};
  try { colState = JSON.parse(localStorage.getItem(STORAGE_KEY)) || {}; } catch(e) {}

  function applyVisibility() {
    var cells = document.querySelectorAll('th[data-col], td[data-col]');
    for (var i = 0; i < cells.length; i++) {
      var col = cells[i].getAttribute('data-col');
      cells[i].classList.toggle('col-hidden', colState[col] === false);
    }
    var cbs = document.querySelectorAll('#col-selector input[data-col]');
    for (var j = 0; j < cbs.length; j++) {
      cbs[j].checked = colState[cbs[j].getAttribute('data-col')] !== false;
    }
  }

  var selector = document.getElementById('col-selector');
  if (selector) selector.addEventListener('change', function(e) {
    if (e.target.type === 'checkbox') {
      colState[e.target.getAttribute('data-col')] = e.target.checked;
      localStorage.setItem(STORAGE_KEY, JSON.stringify(colState));
      applyVisibility();
    }
  });

  if (colState.notes === undefined) {
    colState.notes = false;
    colState.last_seen = false;
    colState.opnsense_ipv6 = false;
    localStorage.setItem(STORAGE_KEY, JSON.stringify(colState));
  }
  applyVisibility();

  // Auto-Known: typing a name ticks "known"
  var nameInputs = document.querySelectorAll('.name-input');
  for (var k = 0; k < nameInputs.length; k++) {
    nameInputs[k].addEventListener('input', function() {
      if (this.value.trim()) {
        var cb = this.closest('tr').querySelector('.known-cb');
        if (cb) cb.checked = true;
      }
    });
  }

  // Copy-Hostname: button copies the hostname into the name field
  var copyBtns = document.querySelectorAll('.copy-hostname-btn');
  for (var m = 0; m < copyBtns.length; m++) {
    copyBtns[m].addEventListener('click', function() {
      var row = this.closest('tr');
      var hostTd = row.querySelector('[data-col="hostname"]');
      var hostname = hostTd ? hostTd.textContent.trim() : '';
      if (hostname && hostname !== '—') {
        var ni = row.querySelector('.name-input');
        if (ni) { ni.value = hostname; ni.dispatchEvent(new Event('input', {bubbles: true})); }
      }
    });
  }

  function toggleEditMode() {
    var active = document.body.classList.toggle('edit-active');
    var toggles = document.querySelectorAll('.edit-toggle-btn');
    for (var t = 0; t < toggles.length; t++) toggles[t].hidden = active;
    var controls = document.querySelectorAll('.edit-controls-row');
    for (var c = 0; c < controls.length; c++) controls[c].hidden = !active;
    var views = document.querySelectorAll('.view-mode');
    for (var i = 0; i < views.length; i++) views[i].hidden = active;
    var edits = document.querySelectorAll('.edit-mode');
    for (var j = 0; j < edits.length; j++) edits[j].hidden = !active;
  }
  var togglers = document.querySelectorAll('.js-edit-toggle');
  for (var n = 0; n < togglers.length; n++) togglers[n].addEventListener('click', toggleEditMode);
})();
