const en = {
  open: "Open chat",
  close: "Close chat",
  online: "Online",
  offline: "Offline",
  placeholder: "Type your question",
  send: "Send message",
  unread: "Unread:",
  you: "You:",
};

/** Keys match Chat.WidgetLanguageChoices in adey_apps/rag/models.py */
const LANGUAGES: Record<string, typeof en> = {
  en,
  am: {
    open: "ውይይት ክፈት",
    close: "ውይይት ዝጋ",
    online: "በመስመር ላይ",
    offline: "ከመስመር ውጭ",
    placeholder: "ጥያቄዎን ይጻፉ",
    send: "መልእክት ላክ",
    unread: "ያልተነበቡ፦",
    you: "እርስዎ፦",
  },
  ar: {
    open: "فتح المحادثة",
    close: "إغلاق المحادثة",
    online: "متصل",
    offline: "غير متصل",
    placeholder: "اكتب سؤالك",
    send: "إرسال الرسالة",
    unread: "غير مقروءة:",
    you: "أنت:",
  },
  es: {
    open: "Abrir el chat",
    close: "Cerrar el chat",
    online: "En línea",
    offline: "Sin conexión",
    placeholder: "Escribe tu pregunta",
    send: "Enviar mensaje",
    unread: "Sin leer:",
    you: "Tú:",
  },
  fr: {
    open: "Ouvrir le chat",
    close: "Fermer le chat",
    online: "En ligne",
    offline: "Hors ligne",
    placeholder: "Écrivez votre question",
    send: "Envoyer le message",
    unread: "Non lus :",
    you: "Vous :",
  },
};

export const translate = (language: string) => LANGUAGES[language] ?? en;
