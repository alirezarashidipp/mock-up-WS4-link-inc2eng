(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const stages = Array.from(el('flow-nav').children);
  const incident = {
    classified_supplier_name: 'BT',
    incident_description: 'The London office lost connectivity on a British Telecom circuit.',
    supplier_product_or_service: 'Managed WAN connectivity',
    problem_root_cause: 'Fibre cut on the provider network',
  };
  const groups = [
    ['British Telecom', 30],
    ['British Telecommunications', 25],
    ['BT Dental', 40],
    ['British Telecom Ireland', 15],
    ['BT Travel', 30],
  ];
  const initial = [1, 1, 0, 1, 0];
  const keep = initial.slice();
  const total = groups.reduce((sum, group) => sum + group[1], 0);
  const reviewed = [1, 8, 31, 32, 96];
  // Fictional Linking outcomes in descending order of service fit.
  const linked = [
    [1, 'London WAN circuit repair', 'Covers this office and a fibre cut on the managed circuit.'],
    [31, 'Managed WAN restoration', 'Covers WAN outages across London sites.'],
    [8, 'Local access maintenance', 'Covers the last mile of the affected connection.'],
    [32, 'Regional network operations', 'Includes incident restoration across the UK network.'],
    [96, 'Cross-border carrier support', 'Includes recovery for the London end of this circuit.'],
  ];
  const label = n => 'ENG-' + String(n).padStart(4, '0');
  const calls = n => n + (n === 1 ? ' call' : ' calls');
  let step = 2;

  const fields = {
    classified_supplier_name: 'Supplier name',
    incident_description: 'Description',
    supplier_product_or_service: 'Product or service',
    problem_root_cause: 'Root cause',
  };
  for (const [key, value] of Object.entries(incident)) {
    const title = document.createElement('dt');
    title.textContent = fields[key];
    title.title = key;
    const field = document.createElement('dd');
    field.textContent = value;
    el('flow-fields').append(title,field);
  }
  el('expansion-answer').textContent = JSON.stringify({
    alternative_names: ['British Telecom', 'British Telecommunications']
  }, null, 2);
  el('filter-request').textContent = JSON.stringify({
    incident,
    suppliers: {
      columns: ['supplier_number', 'THIRD_PARTY_NORMALISED_NAME'],
      rows: groups.map(([name], i) => [i + 1, name])
    }
  }, null, 2);

  const rows = [];
  const dots = [];
  groups.forEach(([name, count], i) => {
    const row = el('flow-rows').insertRow();
    const th = document.createElement('th');
    th.scope = 'row';
    th.textContent = i + 1;
    row.append(th);
    for (const value of [name, count]) row.insertCell().textContent = value;
    const button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('aria-label', 'Keep ' + name);
    button.onclick = () => { keep[i] = 1 - keep[i]; update(); };
    row.insertCell().append(button);
    rows.push({row, button});
    for (let j = 0; j < count; j++) {
      const dot = document.createElement('i');
      dots.push({dot, group:i});
      el('flow-dots').append(dot);
    }
  });

  function update() {
    const retained = id => keep[dots[id - 1].group] === 1;
    const count = groups.reduce((sum, group, i) => sum + group[1] * keep[i], 0);
    const dropped = total - count;
    const reduction = (100 * dropped / total).toFixed(1).replace(/\.0$/, '') + '%';
    const correct = reviewed.filter(retained);
    const recall = (100 * correct.length / reviewed.length) + '%';
    const confirmed = linked.filter(([id]) => retained(id));
    const winners = confirmed.slice(0,3);
    const batches = [];
    for (let remaining = count; remaining > 0; remaining -= 20) batches.push(Math.min(remaining, 20));
    const rankCalls = Number(confirmed.length > 1);
    const modelCalls = 2 + batches.length + rankCalls;
    rows.forEach(({row, button}, i) => {
      row.classList.toggle('retained', !!keep[i]);
      button.setAttribute('aria-pressed', String(!!keep[i]));
      button.textContent = keep[i] ? '1  Keep' : '0  Drop';
    });
    for (const {dot, group} of dots) dot.classList.toggle('retained', !!keep[group]);
    el('flow-count').textContent = count;
    el('flow-reduced').textContent = dropped + ' excluded · ' + reduction + ' reduction';
    el('flow-groups').textContent = keep.filter(Boolean).length + ' of 5 groups kept';
    el('flow-batches').textContent = calls(batches.length);
    el('flow-rank').textContent = winners.length + ' ranked · ' + confirmed.length + ' linked';
    el('keep-answer').textContent = JSON.stringify({keep});
    el('flow-reset').disabled = keep.every((bit, i) => bit === initial[i]);
    el('batch-heading').textContent = count + ' engagements · ' + calls(batches.length);
    el('batch-pills').replaceChildren();
    batches.forEach((size, i) => {
      const pill = document.createElement('span');
      pill.textContent = 'Batch ' + (i + 1) + ' · ' + size;
      el('batch-pills').append(pill);
    });
    el('batch-overview').textContent = count
      ? 'In this simulation, ' + confirmed.length + ' of the ' + count + ' retained engagements receive LINKED.'
      : 'Finding records NO_MATCH. Linking skips this incident.';
    el('rank-heading').textContent = confirmed.length ? 'Top ' + winners.length + ' of ' + confirmed.length + ' confirmed links' : 'No confirmed links to rank';
    el('rank-intro').textContent = rankCalls ? 'One ranking call compares the confirmed links by evidence of service fit.' : 'No ranking call is required.';
    el('flow-ranked').replaceChildren();
    winners.forEach(([id, title, reason], i) => {
      const item = document.createElement('li');
      const heading = document.createElement('strong');
      heading.textContent = 'Rank ' + (i + 1) + '  ·  ' + label(id) + '  ·  ' + title;
      item.append(heading);
      if (rankCalls) item.append(document.createTextNode(reason));
      el('flow-ranked').append(item);
    });
    const measures = [
      ['Before filter', total + ' IDs'],
      ['After filter', count + ' IDs'],
      ['Recall', correct.length + '/' + reviewed.length + ' · ' + recall],
      ['Correct IDs lost', reviewed.length - correct.length],
      ['Model calls', modelCalls],
    ];
    el('flow-summary').replaceChildren();
    for (const [title, value] of measures) {
      const line = document.createElement('div');
      const amount = document.createElement('b');
      amount.textContent = value;
      line.append(title,amount);
      el('flow-summary').append(line);
    }
    const lost = reviewed.filter(id => !retained(id)).map(label);
    el('flow-ids').textContent = 'Reviewed IDs · ' + reviewed.map(label).join(', ');
    el('impact-note').classList.toggle('lost', !!lost.length);
    el('impact-note').textContent = lost.length ? 'Removed correct IDs · ' + lost.join(', ') :
      'All five reviewed IDs survive. Try dropping British Telecom Ireland to see how a single decision affects recall.';
    el('call-counts').textContent = '2 Finding + ' + batches.length + ' Linking + ' + rankCalls + ' Ranking';
  }

  function show(index) {
    step = index;
    stages.forEach((button,i) => {
      el(button.getAttribute('aria-controls')).hidden = i !== step;
      if (i === step) button.setAttribute('aria-current','step');
      else button.removeAttribute('aria-current');
    });
    el('flow-back').disabled = step === 0;
    el('flow-next').textContent = ['Find matches →','Filter suppliers →','Check service fit →','Rank links →','Start again ↺'][step];
  }
  stages.forEach((button,i) => { button.onclick = () => show(i); });
  function reset() {
    keep.splice(0,keep.length,...initial);
    update();
  }
  el('flow-reset').onclick = reset;
  el('flow-back').onclick = () => show(step - 1);
  el('flow-next').onclick = () => {
    if (step === stages.length - 1) { reset(); show(0); }
    else show(step + 1);
  };
  update();
  show(step);
})();
