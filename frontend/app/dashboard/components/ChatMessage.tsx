import { AI } from "@/app/constants/consts";

type PropType = {
  message: string;
  message_type: string;
  sender?: string;
  textColor: string;
  backgroundColor: string;
};
const ChatMessage = ({
  message,
  message_type,
  sender,
  textColor,
  backgroundColor,
}: PropType) => {
  if (sender === "SYSTEM") {
    return <p className="my-5 text-center text-xs text-slate-500">{message}</p>;
  }
  return (
    <div
      className={`flex w-full my-5 ${
        message_type === AI ? "justify-start" : "justify-end"
      }`}
    >
      <div
        className="w-60 min-h-8 rounded-xl text-[#363636] text-left p-3"
        style={{
          backgroundColor: backgroundColor,
        }}
      >
        {sender === "AGENT" && (
          <p className="text-xs font-semibold" style={{ color: textColor }}>
            Team
          </p>
        )}
        <p style={{ color: textColor }}>{message}</p>
      </div>
    </div>
  );
};

export default ChatMessage;
