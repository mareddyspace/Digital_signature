/* global Office, sgPost, sgRequest, sgInsert, sgSessionSet */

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
      if (sig.choices && sig.choices.length > 1) {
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
      return sgInsert(item, sig);
    })
    .catch(function (err) {
      show("status", "Could not get your signature from SignGuard: " + (err && err.message ? err.message : err));
    });
}

Office.onReady(function () {
  document.getElementById("refresh").addEventListener("click", refresh);
  refresh();
});
