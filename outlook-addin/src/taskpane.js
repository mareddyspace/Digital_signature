/* global Office, sgPost, sgGet, sgRequest, sgRecipients, sgInsert, sgSessionSet, sgKey, sgAsync, sgHeaders, SIGNGUARD_API */

function show(id, text) {
  document.getElementById(id).textContent = text || "–";
}

function refresh() {
  var item = Office.context.mailbox.item;
  show("status", "Checking…");
  sgRequest(item)
    // The pane may show a Microsoft sign-in pop-up if Outlook can't sign in silently.
    .then(function (body) {
      return sgPost("/addin/signature", body, true, 4, function () { show("status", "SignGuard is starting up. Trying again…"); });
    })
    .then(function (sig) {
      show("template", sig.template_name || "No signature");
      show("reason", sig.reason);
      show("rtype", sig.recipient_type === "internal" ? "Colleagues only" : "Includes people outside the company");
      // Why each recipient counts as a colleague or not (textContent only: addresses are untrusted).
      var why = document.getElementById("why");
      why.innerHTML = "";
      (sig.recipient_checks || []).forEach(function (c) {
        var li = document.createElement("li");
        li.textContent = (c.internal ? "Colleague: " : "Outside: ") + c.email + " (" + c.why + ")";
        why.appendChild(li);
      });
      document.getElementById("build").textContent = sig.build ? "SignGuard build " + sig.build : "";
      // Signatures this person may switch to for this email (set by an admin). Text only: names are data.
      var ch = document.getElementById("choices");
      ch.innerHTML = "";
      if (false && sig.choices && sig.choices.length > 1) {  // superseded by "Your signatures" below
        var label = document.createElement("div");
        label.className = "label";
        label.textContent = "Use a different signature";
        ch.appendChild(label);
        sig.choices.forEach(function (c) {
          var b = document.createElement("button");
          b.type = "button";
          b.textContent = c.name + (c.id === sig.template_id ? " (in use)" : "");
          b.disabled = c.id === sig.template_id;
          b.style.cssText = "display:block;width:100%;margin:4px 0;text-align:left";
          b.addEventListener("click", function () {
            sgSessionSet(item, "sgChoice", String(c.id)).then(refresh);
          });
          ch.appendChild(b);
        });
      }
      show("code", sig.verification_code || "Not needed for colleagues");
      var w = document.getElementById("warnings");
      w.innerHTML = "";
      var box = document.createElement("div");
      if (sig.warnings && sig.warnings.length) {
        box.className = "warn";
        box.textContent = sig.warnings.join(" ");
      } else if (sig.on_behalf_of) {
        box.className = "ok";
        box.textContent = "Approved: you are sending on behalf of " + sig.on_behalf_of + ".";
      }
      if (box.textContent) w.appendChild(box);
      // Sandboxed so template HTML can never run script inside the add-in.
      document.getElementById("preview").srcdoc = sig.html || "";
      show("status", "");
      return sgInsert(item, sig).then(function () { return loadPicker(); });
    })
    .catch(function (err) {
      show("status", "Could not get your signature from SignGuard: " + (err && err.message ? err.message : err));
    });
}

// ---------------------------------------------------------------- your signatures (picker)

var picker = { list: [], rtype: "", timer: null };

/** PUT to the SignGuard API (setting a default). */
function sgPut(path, body) {
  return sgHeaders(true).then(function (headers) {
    return fetch(SIGNGUARD_API + path, { method: "PUT", headers: headers, body: JSON.stringify(body) }).then(function (res) {
      if (!res.ok) return res.json().catch(function () { return {}; }).then(function (b) { throw new Error(b.detail || ("SignGuard API " + res.status)); });
      return res.json();
    });
  });
}

function sync(text, kind) {
  var el = document.getElementById("sync");
  el.textContent = text;
  el.className = kind || "muted";
}

/** Every signature assigned to you, drawn exactly as it would go into this email. */
function loadPicker() {
  var item = Office.context.mailbox.item;
  sync("Syncing your signatures…");
  return sgRequest(item)
    .then(function (body) { return sgPost("/addin/signatures", body, true, 2); })
    .then(function (r) {
      picker.list = r.signatures || [];
      picker.rtype = r.recipient_type;
      var t = new Date(r.synced_at + "Z");
      sync("Synced " + t.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) + " · " + picker.list.length + " signature" +
        (picker.list.length === 1 ? "" : "s") + " assigned to you", "muted");
      renderPicker();
    })
    .catch(function (err) { sync("Couldn't sync your signatures: " + (err && err.message ? err.message : err) + ". Press Refresh signature to try again.", "warn"); });
}

function renderPicker() {
  var box = document.getElementById("sigList");
  var q = document.getElementById("sigSearch").value.trim().toLowerCase();
  box.innerHTML = "";
  var audience = picker.rtype === "internal" ? "colleagues" : "outside";
  picker.list.filter(function (s) { return !q || (s.name + " " + (s.description || "")).toLowerCase().indexOf(q) !== -1; }).forEach(function (s) {
    var card = document.createElement("div");
    card.className = "sigcard" + (s.in_use ? " inuse" : "");
    var name = document.createElement("div");
    name.className = "name";
    name.textContent = s.name;  // text only: names are data
    var star = document.createElement("button");
    star.type = "button";
    star.className = "star" + (s.favourite ? " on" : "");
    star.textContent = s.favourite ? "\u2605" : "\u2606";
    star.title = s.favourite ? "Remove from favourites" : "Add to favourites (listed first)";
    star.setAttribute("aria-pressed", s.favourite ? "true" : "false");
    star.addEventListener("click", function () { setFavourite(s, !s.favourite); });
    name.appendChild(star);
    card.appendChild(name);
    var badges = document.createElement("div");
    badges.className = "badges";
    var kinds = { plain: "Plain text", basic: "Basic corporate", full: "Full professional", client: "Client-specific" };
    [kinds[s.kind] || kinds.full].concat(s.client ? [s.client.name + (s.client.designation ? " · " + s.client.designation : "")] : [])
      .concat(s.in_use ? ["In this email"] : []).concat(s.rules_pick ? ["Rules' choice"] : [])
      .concat((s.default_for || []).map(function (a) { return "Your default for " + (a === "internal" ? "colleagues" : "outside"); }))
      .concat(s.fits_this_email ? [] : [s.why_not || ("For " + (s.audiences.indexOf("internal") !== -1 ? "colleagues" : "outside") + " only")])
      .forEach(function (b) { var x = document.createElement("span"); x.textContent = b; badges.appendChild(x); });
    card.appendChild(badges);
    if (s.html) {
      var frame = document.createElement("iframe");
      frame.setAttribute("sandbox", "");  // signature HTML can never run script here
      frame.title = "Preview of " + s.name;
      frame.srcdoc = s.html;
      card.appendChild(frame);
    }
    var acts = document.createElement("div");
    acts.className = "acts";
    if (s.fits_this_email && !s.in_use) {
      var use = document.createElement("button");
      use.type = "button";
      use.textContent = "Use in this email";
      use.addEventListener("click", function () { useSignature(s); });
      acts.appendChild(use);
    }
    if (s.fits_this_email) {
      var isDefault = (s.default_for || []).indexOf(picker.rtype) !== -1;
      var def = document.createElement("button");
      def.type = "button";
      def.className = "secondary";
      def.textContent = isDefault ? "Stop using as default" : "Make default for " + audience;
      def.addEventListener("click", function () { setDefault(isDefault ? null : s.id); });
      acts.appendChild(def);
    }
    if (acts.childNodes.length) card.appendChild(acts);
    box.appendChild(card);
  });
  if (!box.childNodes.length) {
    var none = document.createElement("div");
    none.className = "muted";
    none.textContent = q ? "No signature matches." : "No signatures are assigned to you yet.";
    box.appendChild(none);
  }
}

/** Star or unstar a signature; favourites are listed first, here and on every device. */
function setFavourite(s, on) {
  sgPut("/addin/favourite", { template_id: s.id, favourite: on })
    .then(function () { s.favourite = on; renderPicker(); })
    .catch(function (e) { sync("Couldn't save the favourite: " + (e && e.message ? e.message : e)); });
}

/** Put this signature in the email, replacing SignGuard's current one (never stacking), and keep it at Send. */
function useSignature(s) {
  var item = Office.context.mailbox.item;
  sync("Switching to " + s.name + "…");
  sgSessionSet(item, "sgChoice", String(s.id))
    .then(function () { return sgSessionSet(item, "sgOccasion", ""); })
    .then(refresh)
    .catch(function (err) { sync("Couldn't switch: " + (err && err.message ? err.message : err), "warn"); });
}

function setDefault(id) {
  var item = Office.context.mailbox.item;
  sync("Saving your default…");
  sgPut("/addin/default", { recipient_type: picker.rtype, template_id: id })
    // A new default applies to this email too, unless you picked one for it.
    .then(function () { return sgSessionSet(item, "sgChoice", ""); })
    .then(refresh)
    .catch(function (err) { sync("Couldn't save your default: " + (err && err.message ? err.message : err), "warn"); });
}

/** Recipients changed (colleagues vs outside may change which signatures fit): refresh, a moment after typing stops. */
function onRecipientsChanged() {
  clearTimeout(picker.timer);
  picker.timer = setTimeout(refresh, 1500);
}

Office.onReady(function () {
  document.getElementById("refresh").addEventListener("click", refresh);
  document.getElementById("sigSearch").addEventListener("input", renderPicker);
  var item = Office.context.mailbox.item;
  if (item && item.addHandlerAsync && Office.EventType.RecipientsChanged) {
    item.addHandlerAsync(Office.EventType.RecipientsChanged, onRecipientsChanged, function () {});
  }
  // Admin changes (a new signature approved, a rule changed) show without reopening the panel.
  setInterval(loadPicker, 5 * 60 * 1000);
  refresh();
});

// ---------------------------------------------------------------- occasion messages

// Everything shown here is set with textContent or in a sandboxed frame: names and wording are data.

var occ = { loaded: false, templates: [], person: null, schedule: null, inserted: false, timer: null, cat: null, runId: null };

function el(id) { return document.getElementById(id); }

function occSay(text, kind) {
  var s = el("occStatus");
  s.textContent = text || "";
  s.className = kind || "muted";
}

function showPane(which) {
  var occTab = which === "occ";
  el("paneOcc").className = occTab ? "" : "hidden";
  el("paneSig").className = occTab ? "hidden" : "";
  el("tabOcc").className = occTab ? "on" : "";
  el("tabSig").className = occTab ? "" : "on";
  el("tabOcc").setAttribute("aria-selected", String(occTab));
  el("tabSig").setAttribute("aria-selected", String(!occTab));
  if (occTab) occLoad();
}

function occOption(select, value, label) {
  var o = document.createElement("option");
  o.value = value;
  o.textContent = label;
  select.appendChild(o);
}

function occLoad() {
  if (occ.loaded) return;
  occSay("Loading…");
  Promise.all([sgGet("/occasions/catalogue", true), sgGet("/occasions/mine", true)]).then(function (parts) {
    occ.loaded = true;
    var cat = occ.cat = parts[0];
    var kinds = el("occKind");
    kinds.innerHTML = "";
    var groups = cat.categories || { "": Object.keys(cat.occasions) };
    Object.keys(groups).forEach(function (g) {
      var parent = kinds;
      if (g) { parent = document.createElement("optgroup"); parent.label = g; kinds.appendChild(parent); }
      groups[g].forEach(function (k) { if (cat.occasions[k]) occOption(parent, k, cat.occasions[k]); });
    });
    el("occTone").innerHTML = "";
    Object.keys(cat.tones).forEach(function (k) { occOption(el("occTone"), k, cat.tones[k]); });
    el("occLanguage").innerHTML = "";
    cat.languages.forEach(function (l) { occOption(el("occLanguage"), l, l); });
    el("occSuggest").textContent = cat.engine === "claude" ? "Write wording with AI" : "Suggest wording";
    occShowMine(parts[1]);
    occSay("");
    return occLoadTemplates();
  }).catch(function (err) {
    occSay("Couldn't load occasions: " + (err && err.message ? err.message : err), "warn");
  });
}

function occShowMine(list) {
  var box = el("occMine");
  box.innerHTML = "";
  if (!list || !list.length) return;
  var label = document.createElement("div");
  label.className = "label";
  label.textContent = "Prepared for you";
  box.appendChild(label);
  list.forEach(function (s) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "pick";
    var t = document.createElement("b");
    t.textContent = s.occasion_label + (s.honoree_name ? ": " + s.honoree_name : "");
    b.appendChild(t);
    b.appendChild(document.createTextNode((s.due ? "Due " : "On ") + s.day + (s.note ? " · " + s.note : "")));
    b.addEventListener("click", function () {
      occ.schedule = s;
      Array.prototype.forEach.call(box.querySelectorAll(".pick"), function (x) { x.classList.remove("on"); });
      b.classList.add("on");
      el("occKind").value = s.occasion;
      occ.person = null;
      el("occPerson").value = s.honoree_name || "";
      el("occPerson").dataset.fromSchedule = "1";
      occLoadTemplates(s.template_id);
    });
    box.appendChild(b);
  });
}

function occCurrent() {
  var id = Number(el("occTemplate").value);
  return occ.templates.filter(function (t) { return t.id === id; })[0] || null;
}

function occLoadTemplates(preferId) {
  var kind = el("occKind").value;
  el("occFestivalRow").style.display = kind === "festival" ? "" : "none";
  el("occPromptRow").style.display = kind === "custom" ? "" : "none";
  var toSomeone = occ.cat && (occ.cat.to_someone || []).indexOf(kind) >= 0;
  el("occPersonLabel").textContent = toSomeone ? "Who it's to" : "Who it's about";
  return sgGet("/occasions/templates?occasion=" + encodeURIComponent(kind), true).then(function (list) {
    occ.templates = list.filter(function (t) { return t.status === "approved"; });
    var sel = el("occTemplate");
    sel.innerHTML = "";
    occ.templates.forEach(function (t) { occOption(sel, String(t.id), t.name); });
    occOption(sel, "", "My own words (usual signature)");
    if (preferId) sel.value = String(preferId);
    occFillWording();
  });
}

function occFillWording() {
  var t = occCurrent();
  el("occSubject").value = t ? t.subject : "";
  el("occMessage").value = t ? t.message : "";
  el("occOptions").innerHTML = "";
  el("occFrame").srcdoc = "";
  occ.runId = null;
}

function occFindPeople() {
  var input = el("occPerson");
  var list = el("occPeople");
  occ.person = null;
  input.dataset.fromSchedule = "";
  clearTimeout(occ.timer);
  var q = input.value.trim();
  if (q.length < 2) { list.innerHTML = ""; return; }
  occ.timer = setTimeout(function () {
    sgGet("/occasions/people?q=" + encodeURIComponent(q), true).then(function (people) {
      list.innerHTML = "";
      people.slice(0, 6).forEach(function (p) {
        var li = document.createElement("li");
        var b = document.createElement("button");
        b.type = "button";
        b.textContent = p.name + (p.job_title ? " · " + p.job_title : "");
        b.addEventListener("click", function () {
          occ.person = p;
          input.value = p.name;
          list.innerHTML = "";
        });
        li.appendChild(b);
        list.appendChild(li);
      });
    }).catch(function () { list.innerHTML = ""; });
  }, 300);
}

function occSuggest() {
  var kind = el("occKind").value;
  var prompt = el("occPrompt").value.trim();
  if (kind === "custom" && !prompt) { occSay("Describe what the email should say first.", "warn"); return; }
  occSay("Writing…");
  sgPost("/occasions/generate", { occasion: kind, tone: el("occTone").value || "warm", language: el("occLanguage").value || "English",
    prompt: kind === "custom" ? prompt : "", count: 3 }, true).then(function (r) {
    var box = el("occOptions");
    box.innerHTML = "";
    r.variants.forEach(function (v, i) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "pick";
      var t = document.createElement("b");
      t.textContent = "Option " + (i + 1) + ": " + v.subject;
      b.appendChild(t);
      b.appendChild(document.createTextNode(v.message.slice(0, 160) + (v.message.length > 160 ? "…" : "")));
      b.addEventListener("click", function () {
        el("occSubject").value = v.subject;
        el("occMessage").value = v.message;
        occ.runId = r.run_id || null;
        box.innerHTML = "";
        occPreview();
      });
      box.appendChild(b);
    });
    occSay(r.notice || "", r.notice ? "warn" : "muted");
  }).catch(function (err) { occSay("Couldn't get wording: " + (err && err.message ? err.message : err), "warn"); });
}

/** What SignGuard needs to fill in the message for this email. */
function occBody(req) {
  var t = occCurrent();
  var typed = el("occPerson").value.trim();
  return {
    template_id: t ? t.id : null,
    occasion: el("occKind").value,
    subject: el("occSubject").value,
    message: el("occMessage").value,
    honoree_id: occ.person ? occ.person.id : null,
    honoree_name: occ.person || el("occPerson").dataset.fromSchedule === "1" ? "" : typed,
    festival_name: el("occFestival").value,
    recipients: req.recipients,
    message_type: req.message_type,
    from_email: req.from_email,
    schedule_id: occ.schedule ? occ.schedule.id : null,
    choice: el("occSig").value ? Number(el("occSig").value) : null,
  };
}

function occNotes(r) {
  var box = el("occNotes");
  box.innerHTML = "";
  occSignatures(r);
  if (r.blocking && r.blocking.length) {
    var stop = document.createElement("div");
    stop.className = "warn";
    stop.textContent = "Fix before sending: " + r.blocking.join("; ") + ".";
    box.appendChild(stop);
  } else if (r.ready) {
    var ok = document.createElement("div");
    ok.className = "ok";
    ok.textContent = "Ready: the subject, message and signature passed SignGuard's checks.";
    box.appendChild(ok);
  }
  (r.fixes && r.fixes.length ? ["Fixed automatically: " + r.fixes.join("; ")] : []).concat(r.warnings || []).forEach(function (n) {
    var d = document.createElement("div");
    d.className = "warn";
    d.textContent = n;
    box.appendChild(d);
  });
}

/** Other signatures allowed for this email (the admin's Outlook choices); keeps the current pick. */
function occSignatures(r) {
  var sel = el("occSig");
  var keep = sel.value;
  sel.innerHTML = "";
  occOption(sel, "", "Usual: " + (r.signature_template || "none"));
  (r.choices || []).forEach(function (c) { occOption(sel, String(c.id), c.name); });
  sel.value = (r.choices || []).some(function (c) { return String(c.id) === keep; }) ? keep : "";
  if (keep && sel.value === keep) sel.options[0].textContent = "The usual one";
  el("occSigRow").style.display = (r.choices || []).length ? "" : "none";
}

function occCompose() {
  var item = Office.context.mailbox.item;
  return sgRequest(item).then(function (req) {
    return sgPost("/occasions/compose", occBody(req), true);
  });
}

function occPreview() {
  occSay("Preparing preview…");
  return occCompose().then(function (r) {
    el("occFrame").srcdoc = "<p style=\"font:600 14px Segoe UI,sans-serif;margin:0 0 10px\">" +
      r.subject.replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</p>" + r.html;
    occNotes(r);
    occSay("");
    return r;
  }).catch(function (err) { occSay("Couldn't prepare it: " + (err && err.message ? err.message : err), "warn"); });
}

/** Subject, message at the top of the body, the occasion's signature below. Never sends. */
function occInsert() {
  var item = Office.context.mailbox.item;
  var t = occCurrent();
  occSay(occ.inserted ? "Adding it again…" : "Adding to your email…");
  occCompose().then(function (r) {
    occNotes(r);
    if (!r.ready) {
      occSay("Not added yet: fix what's listed below, then try again.", "warn");
      return null;
    }
    var choice = el("occSig").value;
    // "Message only": the greeting goes in as ordinary email text and the email keeps the signature it has.
    var withSig = el("occWithSig").checked;
    var steps = Promise.resolve();
    if (el("occReplaceSubject").checked && r.subject) {
      steps = steps.then(function () { return sgAsync(function (cb) { item.subject.setAsync(r.subject, cb); }); });
    }
    // HR's prepared message may say who it's to; only filled in when the email has no recipients yet.
    if (occ.schedule && occ.schedule.recipients) {
      steps = steps.then(function () { return sgRecipients(item); }).then(function (now) {
        if (now.length) return null;
        var to = occ.schedule.recipients.split(/[;,\s]+/).filter(Boolean);
        return sgAsync(function (cb) { item.to.setAsync(to, cb); });
      });
    }
    return steps
      .then(function () { return sgAsync(function (cb) { item.body.prependAsync(r.message_html + "<br>", { coercionType: Office.CoercionType.Html }, cb); }); })
      // Remember the occasion for this email: its signature now, and again when Send is pressed.
      // A signature picked here wins over the occasion's own, and is kept at Send.
      .then(function () { return withSig ? sgSessionSet(item, "sgOccasion", t && !choice ? String(t.id) : "") : null; })
      .then(function () { return withSig && choice ? sgSessionSet(item, "sgChoice", choice) : null; })
      .then(function () {
        if (!withSig) return null;
        return sgRequest(item).then(function (req) {
          return sgPost("/addin/signature", req, true).then(function (sig) {
            return sgInsert(item, sig).then(function () { return sgSessionSet(item, "sgFor", sgKey(req)); });
          });
        });
      })
      .then(function () {
        return sgPost("/occasions/used", t ? { template_id: t.id, schedule_id: occ.schedule ? occ.schedule.id : null } : { run_id: occ.runId }, true);
      })
      .then(function () {
        occ.inserted = true;
        el("occInsert").textContent = "Add it again";
        occSay((withSig ? "Message and signature added." : "Message added; your signature is unchanged.") +
          " Read the email through, then press Send when you're ready.", "ok");
      });
  }).catch(function (err) { occSay("Couldn't add it: " + (err && err.message ? err.message : err), "warn"); });
}

Office.onReady(function () {
  el("tabSig").addEventListener("click", function () { showPane("sig"); });
  el("tabOcc").addEventListener("click", function () { showPane("occ"); });
  el("occKind").addEventListener("change", function () { occ.schedule = null; occLoadTemplates(); });
  el("occTemplate").addEventListener("change", occFillWording);
  el("occPerson").addEventListener("input", occFindPeople);
  el("occSuggest").addEventListener("click", occSuggest);
  el("occPreview").addEventListener("click", occPreview);
  el("occSig").addEventListener("change", occPreview);
  el("occInsert").addEventListener("click", occInsert);
});
