self.addEventListener("push", (event) => {
  const payload = event.data?.json();
  if (!payload) return;

  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      tag: payload.alert_id,
      data: { url: payload.url },
      icon: "/icon-192.png",
      ...(payload.urgent === true
        ? {
            requireInteraction: true,
            renotify: true,
            vibrate: [800, 200, 800, 200, 800, 200, 800],
          }
        : { vibrate: [300] }),
    }),
  );
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const client of windows) client.postMessage(payload);
    }),
  );
});

async function openAlert(url) {
  const target = new URL(url, self.location.origin);
  const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  const tab = windows.find((client) => client.url === target.href);
  if (tab) return tab.focus();
  return self.clients.openWindow(target.href);
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(openAlert(event.notification.data.url));
});
