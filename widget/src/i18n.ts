const en = {
  open: "Open chat",
  close: "Close chat",
  connected: "Connected",
  disconnected: "Disconnected",
  team: "Team:",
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
    connected: "ተገናኝቷል",
    disconnected: "ግንኙነቱ ተቋርጧል",
    team: "ቡድን፦",
    placeholder: "ጥያቄዎን ይጻፉ",
    send: "መልእክት ላክ",
    unread: "ያልተነበቡ፦",
    you: "እርስዎ፦",
  },
  ar: {
    open: "فتح المحادثة",
    close: "إغلاق المحادثة",
    connected: "متصل",
    disconnected: "غير متصل",
    team: "الفريق:",
    placeholder: "اكتب سؤالك",
    send: "إرسال الرسالة",
    unread: "غير مقروءة:",
    you: "أنت:",
  },
  es: {
    open: "Abrir el chat",
    close: "Cerrar el chat",
    connected: "Conectado",
    disconnected: "Desconectado",
    team: "Equipo:",
    placeholder: "Escribe tu pregunta",
    send: "Enviar mensaje",
    unread: "Sin leer:",
    you: "Tú:",
  },
  fr: {
    open: "Ouvrir le chat",
    close: "Fermer le chat",
    connected: "Connecté",
    disconnected: "Déconnecté",
    team: "Équipe :",
    placeholder: "Écrivez votre question",
    send: "Envoyer le message",
    unread: "Non lus :",
    you: "Vous :",
  },
};

export const translate = (language: string) => LANGUAGES[language] ?? en;
