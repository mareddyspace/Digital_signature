/*
 * SignGuard event handlers. Outlook runs this file on its own (no task pane open):
 *  - in a browser runtime on Outlook on the web, new Outlook and Mac (via commands.html)
 *  - in a JavaScript-only runtime on classic Outlook for Windows (this file directly)
 * Classic Outlook needs a single plain script: no imports, no modules. serve.js therefore
 * serves /launchevent.js as one file: the MSAL browser library, then SIGNGUARD_ORIGIN, then this.
 */
/* global Office, msal, SIGNGUARD_ORIGIN */

// The add-in host also proxies /api to the SignGuard backend, so the API is on the same origin.
var SIGNGUARD_API = (typeof SIGNGUARD_ORIGIN !== "undefined" ? SIGNGUARD_ORIGIN : "https://localhost:3000") + "/api";

function sgAsync(fn) {
  return new Promise(function (resolve, reject) {
    fn(function (result) {
      if (result.status === Office.AsyncResultStatus.Succeeded) resolve(result.value);
      else reject(result.error);
    });
  });
}

// ---------------------------------------------------------------- sign-in

var sgConfigPromise = null;
var sgMsalPromise = null;

/** {mode: "dev"} or {mode: "entra", tenant_id, client_id, scopes}, from the backend (public IDs only). */
function sgConfig() {
  if (!sgConfigPromise) {
    // A sleeping or unreachable server is worth retrying (sgPost does); anything else is not.
    sgConfigPromise = fetch(SIGNGUARD_API + "/auth/config").then(function (res) {
      if (res.status >= 500) throw { sgRetry: true, message: "SignGuard sign-in settings unavailable (" + res.status + ")" };
      if (!res.ok) throw new Error("SignGuard sign-in settings unavailable (" + res.status + ")");
      return res.json();
    }, function (err) {
      throw { sgRetry: true, message: (err && err.message) || "network error" };
    });
    sgConfigPromise.catch(function () { sgConfigPromise = null; });
  }
  return sgConfigPromise;
}

function sgNaaSupported() {
  try {
    return Office.context.requirements.isSetSupported("NestedAppAuth", "1.1");
  } catch (e) {
    return false;
  }
}

/** MSAL with nested app authentication: Outlook signs the user in; no password or pop-up in events. */
function sgMsal(cfg) {
  if (!sgMsalPromise) {
    if (typeof msal === "undefined" || !msal.createNestablePublicClientApplication) {
      return Promise.reject(new Error("MSAL library not loaded"));
    }
    sgMsalPromise = msal.createNestablePublicClientApplication({
      auth: { clientId: cfg.client_id, authority: "https://login.microsoftonline.com/" + cfg.tenant_id },
      cache: { cacheLocation: "localStorage" },
    });
    sgMsalPromise.catch(function () { sgMsalPromise = null; });
  }
  return sgMsalPromise;
}

/**
 * An access token for the SignGuard API. interactive=true may show a Microsoft sign-in pop-up,
 * which is only allowed from the task pane, never from an event handler.
 */
function sgToken(interactive) {
  return sgConfig().then(function (cfg) {
    if (cfg.mode !== "entra") return null;
    if (!sgNaaSupported()) throw new Error("This version of Outlook can't sign in to add-ins (nested app authentication). Update Outlook, or use Copy to Outlook in SignGuard.");
    return sgMsal(cfg).then(function (app) {
      var request = { scopes: cfg.scopes };
      return app.acquireTokenSilent(request).catch(function (err) {
        if (!interactive) throw err;
        return app.acquireTokenPopup(request);
      });
    }).then(function (result) { return result.accessToken; });
  });
}

function sgHeaders(interactive) {
  return Promise.all([sgConfig(), sgToken(interactive)]).then(function (parts) {
    var headers = { "Content-Type": "application/json" };
    if (parts[0].mode === "dev") {
      // Development backends only. A backend in Microsoft mode refuses this header.
      headers["X-Dev-User"] = Office.context.mailbox.userProfile.emailAddress;
    } else {
      headers.Authorization = "Bearer " + parts[1];
    }
    return headers;
  });
}

function sgWait(ms) {
  return new Promise(function (resolve) { setTimeout(resolve, ms); });
}

/**
 * POST to the SignGuard API. A server that is waking up (a free host sleeps when idle) or briefly
 * unreachable answers with a network error or 5xx: try again after a pause, up to `retries` times,
 * calling onRetry first so the user can be told. Sign-in and permission errors are never retried.
 */
function sgPost(path, body, interactive, retries, onRetry) {
  var left = typeof retries === "number" ? retries : 0;
  return sgHeaders(interactive).then(function (headers) {
    return fetch(SIGNGUARD_API + path, { method: "POST", headers: headers, body: JSON.stringify(body) })
      .then(function (res) {
        if (res.status >= 500) throw { sgRetry: true, message: "SignGuard API " + res.status };
        if (!res.ok) throw new Error("SignGuard API " + res.status);
        return res.json();
      }, function (err) {
        throw { sgRetry: true, message: (err && err.message) || "network error" };
      });
  }).catch(function (err) {
    if (!err || !err.sgRetry || left <= 0) throw (err && err.sgRetry ? new Error(err.message) : err);
    if (onRetry) onRetry();
    // 8 + 12 + 15 + 20 s: a free Render server can take about 50 s to wake up.
    var pause = left > 3 ? 8000 : left > 2 ? 12000 : left > 1 ? 15000 : 20000;
    return sgWait(pause).then(function () { return sgPost(path, body, interactive, left - 1, onRetry); });
  });
}

/** GET from the SignGuard API (the task pane's lists). No retries: the pane shows the error and a Refresh button. */
function sgGet(path, interactive) {
  return sgHeaders(interactive).then(function (headers) {
    return fetch(SIGNGUARD_API + path, { headers: headers }).then(function (res) {
      if (!res.ok) throw new Error("SignGuard API " + res.status);
      return res.json();
    });
  });
}

// ---------------------------------------------------------------- reading the message

function sgRecipients(item) {
  var fields = [item.to, item.cc, item.bcc].filter(Boolean);
  return Promise.all(
    fields.map(function (f) {
      return sgAsync(function (cb) { f.getAsync(cb); }).catch(function () { return []; });
    })
  ).then(function (lists) {
    var out = [];
    lists.forEach(function (list) {
      (list || []).forEach(function (r) { if (r.emailAddress) out.push(r.emailAddress); });
    });
    return out;
  });
}

function sgFromAddress(item) {
  if (!item.from || !item.from.getAsync) return Promise.resolve(null);
  return sgAsync(function (cb) { item.from.getAsync(cb); })
    .then(function (from) { return from && from.emailAddress ? from.emailAddress : null; })
    .catch(function () { return null; });
}

/** "new", "reply" or "forward" (Mailbox 1.10). Older clients: a conversation means reply or forward. */
function sgComposeType(item) {
  if (item.getComposeTypeAsync) {
    return sgAsync(function (cb) { item.getComposeTypeAsync(cb); })
      .then(function (v) {
        var t = v && v.composeType;
        return t === "reply" ? "reply" : t === "forward" ? "forward" : "new";
      })
      .catch(function () { return item.conversationId ? "reply" : "new"; });
  }
  return Promise.resolve(item.conversationId ? "reply" : "new");
}

function sgSessionGet(item, key) {
  if (!item.sessionData) return Promise.resolve(null);
  return sgAsync(function (cb) { item.sessionData.getAsync(key, cb); }).catch(function () { return null; });
}

function sgSessionSet(item, key, value) {
  if (!item.sessionData) return Promise.resolve();
  return sgAsync(function (cb) { item.sessionData.setAsync(key, value || "", cb); }).catch(function () {});
}

function sgNotify(item, text, isError) {
  if (!item.notificationMessages) return Promise.resolve();
  return sgAsync(function (cb) {
    item.notificationMessages.replaceAsync("signguard", {
      type: isError
        ? Office.MailboxEnums.ItemNotificationMessageType.ErrorMessage
        : Office.MailboxEnums.ItemNotificationMessageType.InformationalMessage,
      message: String(text).slice(0, 150),
      icon: "Icon.16x16",
      persistent: false,
    }, cb);
  }).catch(function () {});
}

function sgClearNotice(item) {
  if (!item.notificationMessages) return Promise.resolve();
  return sgAsync(function (cb) { item.notificationMessages.removeAsync("signguard", cb); }).catch(function () {});
}

/** Everything the API needs about the open message. */
function sgRequest(item) {
  return Promise.all([sgRecipients(item), sgFromAddress(item), sgSessionGet(item, "sgCode"), sgComposeType(item), sgSessionGet(item, "sgChoice"),
    sgSessionGet(item, "sgOccasion")])
    .then(function (parts) {
      return {
        recipients: parts[0],
        from_email: parts[1],
        previous_code: parts[2] || null,
        message_type: parts[3],
        client: "outlook",
        // A signature picked in the SignGuard panel for this email (SignGuard checks it's allowed).
        choice: parts[4] ? Number(parts[4]) : null,
        // An occasion message put in from the panel: its signature is used (SignGuard checks it's allowed),
        // here and in the check when Send is pressed.
        occasion: parts[5] ? Number(parts[5]) : null,
      };
    });
}

/** Stop Outlook adding the user's own signature on top of ours (Mailbox 1.10). */
function sgDisableClientSignature(item) {
  if (!item.disableClientSignatureAsync) return Promise.resolve();
  return sgAsync(function (cb) { item.disableClientSignatureAsync(cb); }).catch(function () {});
}

/** Put the HTML in Outlook's signature area. It replaces SignGuard's previous signature, never stacks. */
function sgInsert(item, sig) {
  var steps = [sgSessionSet(item, "sgCode", sig.verification_code),
    // What Send checks: the approved signature's text and links (see sgLockCheck).
    sgSessionSet(item, "sgLock", sig.html && sig.lock ? JSON.stringify(sig.lock) : "")];
  if (sig.html) {
    if (sig.warnings && sig.warnings.length) steps.push(sgNotify(item, sig.warnings[0], false));
    else steps.push(sgClearNotice(item));  // e.g. an earlier "SignGuard is starting up" message
    // Only now that SignGuard has a signature is the user's own Outlook signature switched off.
    steps.push(sgDisableClientSignature(item).then(function () {
      return sgAsync(function (cb) {
        // A plain-text signature goes in as ordinary, editable text; graphical ones as one locked block.
        item.body.setSignatureAsync(sig.kind === "plain" ? sig.html : sgFixed(sig.html), { coercionType: Office.CoercionType.Html }, cb);
      });
    }));
  } else {
    // No rule matched: say so, and leave the user's own Outlook signature in place.
    steps.push(sgNotify(item, "SignGuard has no signature for this email (" + (sig.reason || "no rule matches") + "). Your own Outlook signature is used.", false));
  }
  return Promise.all(steps);
}

/** The signature as one block that can't be clicked into or dragged apart while writing: not editable,
 * pictures not draggable. Outlook on the web and the new Outlook honour this; classic Outlook for Windows
 * ignores it, and there the check at Send puts back anything changed. Recipients see no difference. */
function sgFixed(html) {
  return '<div contenteditable="false">' + String(html || "").replace(/<img\b/gi, '<img draggable="false"') + "</div>";
}

/** Who the signature was made for: recipients and sender, in a stable order. */
function sgKey(body) {
  return (body.from_email || "").toLowerCase() + "|" + body.recipients.map(function (r) { return r.toLowerCase(); }).sort().join(",");
}

/** Ask SignGuard for the right signature and put it in the email. */
function sgApplySignature(event) {
  var item = Office.context.mailbox.item;
  sgRequest(item)
    // Up to 5 attempts over about 55 seconds: enough for a sleeping server to wake up.
    .then(function (body) {
      return sgPost("/addin/signature", body, false, 4, function () {
        sgNotify(item, "SignGuard is starting up; your signature will be added in a moment.", false);
      }).then(function (sig) {
        return sgInsert(item, sig).then(function () { return sgSessionSet(item, "sgFor", sgKey(body)); });
      });
    })
    .catch(function (err) {
      console.error("SignGuard: could not set the signature", err);
      return sgNotify(item, "SignGuard couldn't add your signature. Open SignGuard on the ribbon to sign in or see why.", true);
    })
    .then(function () { event.completed(); });
}

function onNewMessageComposeHandler(event) {
  sgApplySignature(event);
}

function onMessageRecipientsChangedHandler(event) {
  sgApplySignature(event);
}

function onMessageFromChangedHandler(event) {
  sgApplySignature(event);
}

/** If the recipients changed since the signature was added (e.g. someone was added just before
 * pressing Send), get the right signature now. One quick try; on any failure the email still goes. */
function sgRecheck(item) {
  return Promise.all([sgRequest(item), sgSessionGet(item, "sgFor")]).then(function (parts) {
    var body = parts[0];
    if (!parts[1] || parts[1] === sgKey(body)) return null;
    return sgPost("/addin/signature", body, false, 0).then(function (sig) {
      if (!sig.html) return null;
      return sgInsert(item, sig).then(function () { return sgSessionSet(item, "sgFor", sgKey(body)); });
    });
  }).catch(function (err) { console.error("SignGuard: send-time check failed", err); });
}

/** The words in some HTML, letters and digits only, lower case: the same as SignGuard's
 * signature.lock_text, so spacing or markup Outlook adds doesn't count as a change. No DOM here:
 * Outlook for Windows runs this file without one. */
function sgLockText(html) {
  return String(html || "")
    .replace(/<!--[\s\S]*?-->/g, " ")
    .replace(/<(style|script|head)\b[\s\S]*?<\/\1>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&#?\w+;/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "");
}

/** Is the approved signature still in the email, unchanged? Its text must be there in full and
 * every one of its links must still be present. Resolves true when there's nothing to check. */
function sgLockCheck(item) {
  return sgSessionGet(item, "sgLock").then(function (raw) {
    if (!raw) return true;
    var lock;
    try { lock = JSON.parse(raw); } catch (e) { return true; }
    return sgAsync(function (cb) { item.body.getAsync(Office.CoercionType.Html, cb); }).then(function (html) {
      var hrefs = String(html || "").replace(/&amp;/g, "&");
      var textOk = !lock.text || sgLockText(html).indexOf(lock.text) !== -1;
      var linksOk = (lock.links || []).every(function (l) { return hrefs.indexOf('"' + l + '"') !== -1; });
      return textOk && linksOk;
    });
  }).catch(function () { return true; });
}

/** The signature is locked: if it was edited or removed, put the approved one back and ask the sender
 * to look before sending. Records that the code was sent. If SignGuard can't be reached the email still goes. */
function onMessageSendHandler(event) {
  var item = Office.context.mailbox.item;
  sgRecheck(item)
    .then(function () { return sgLockCheck(item); })
    .then(function (intact) {
      if (intact) return true;
      // Edited or deleted: fetch the approved signature again and put it back in place of the edited one.
      return sgRequest(item)
        .then(function (body) { return sgPost("/addin/signature", body, false, 0); })
        .then(function (sig) { return sig.html ? sgInsert(item, sig).then(function () { return false; }) : true; })
        .catch(function (err) { console.error("SignGuard: could not restore the signature", err); return true; });
    })
    .then(function (ok) {
      if (!ok) {
        event.completed({
          allowEvent: false,
          errorMessage: "Your email signature is managed by SignGuard and can't be changed. The approved signature has been put back: check the email, then send it.",
        });
        return null;
      }
      return Promise.all([sgSessionGet(item, "sgCode"), sgAsync(function (cb) { item.subject.getAsync(cb); }).catch(function () { return ""; })])
        .then(function (parts) {
          if (!parts[0]) return null;
          return sgPost("/addin/sent", { verification_code: parts[0], subject: parts[1] || "" }, false);
        })
        .catch(function (err) { console.error("SignGuard: could not record send", err); })
        .then(function () { event.completed({ allowEvent: true }); });
    });
}

// The task pane loads this file for its helpers; only the event runtime registers handlers.
if (typeof SG_TASKPANE === "undefined") {
  Office.onReady(function () {});
  Office.actions.associate("onNewMessageComposeHandler", onNewMessageComposeHandler);
  Office.actions.associate("onMessageRecipientsChangedHandler", onMessageRecipientsChangedHandler);
  Office.actions.associate("onMessageFromChangedHandler", onMessageFromChangedHandler);
  Office.actions.associate("onMessageSendHandler", onMessageSendHandler);
}
