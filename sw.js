const notificationCopy = {
  ru: { title: "Новое сообщение", body: "У вас новое сообщение" },
  en: { title: "New message", body: "You have a new message" },
  zh: { title: "新消息", body: "你收到了一条新消息" },
  ko: { title: "새 메시지", body: "새 메시지가 도착했습니다" },
  it: { title: "Nuovo messaggio", body: "Hai ricevuto un nuovo messaggio" },
  de: { title: "Neue Nachricht", body: "Du hast eine neue Nachricht" },
  ja: { title: "新しいメッセージ", body: "新しいメッセージが届きました" },
  kk: { title: "Жаңа хабарлама", body: "Сізге жаңа хабарлама келді" },
  be: { title: "Новае паведамленне", body: "Вы атрымалі новае паведамленне" },
  uk: { title: "Нове повідомлення", body: "Ви отримали нове повідомлення" }
};

self.addEventListener("push", event => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) {}
  const lang = notificationCopy[data.language] ? data.language : "ru";
  const fallback = notificationCopy[lang];
  const options = {
    body: data.body || fallback.body,
    icon: "/static/icon.png",
    badge: "/static/icon.png",
    tag: data.tag || "pixora-message",
    renotify: true,
    data: { url: data.url || "/" }
  };
  event.waitUntil(self.registration.showNotification(data.title || fallback.title, options));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || "/", self.location.origin).href;
  event.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then(windows => {
    const existing = windows.find(client => client.url.startsWith(self.location.origin));
    if (existing) {
      existing.navigate(target);
      return existing.focus();
    }
    return clients.openWindow(target);
  }));
});
