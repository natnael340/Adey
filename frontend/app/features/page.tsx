import React from "react";
import Header from "../components/Header";
import FeaturesList from "./FeaturesList";
import {
  BarChart2,
  Palette,
  Cpu,
  FileText,
  Megaphone,
  MessageSquare,
  Eye,
} from "lucide-react";
import Footer from "../components/Footer";

export default function Page() {
  const features = [
    {
      title: "Chat Widget",
      icon: <MessageSquare size={24} />,
      description:
        "Add a chat widget to your website so visitors can ask questions.",
      bg: "bg-gradient-to-br from-yellow-200 to-yellow-100",
    },
    {
      title: "Analytics",
      icon: <BarChart2 size={24} />,
      description:
        "See message and session counts in your dashboard.",
      bg: "bg-gradient-to-br from-green-200 to-green-100",
    },
    {
      title: "AI Assistant",
      icon: <Cpu size={24} />,
      description:
        "Adey uses recent messages to follow the conversation.",
      bg: "bg-gradient-to-br from-purple-200 to-purple-100",
    },
    {
      title: "Document answers",
      icon: <FileText size={24} />,
      description:
        "Upload policies, price lists and FAQs, then build your assistant to answer questions from them.",
      bg: "bg-gradient-to-br from-blue-200 to-blue-100",
    },
    {
      title: "Chat preview",
      icon: <Eye size={24} />,
      description:
        "Try questions in your dashboard before adding the widget to your site.",
      bg: "bg-gradient-to-br from-indigo-200 to-indigo-100",
    },
    {
      title: "Widget themes",
      icon: <Palette size={24} />,
      description:
        "Choose a colour theme for your chat widget.",
      bg: "bg-gradient-to-br from-pink-200 to-pink-100",
    },
    {
      title: "Conversation takeover",
      icon: <Megaphone size={24} />,
      description:
        "Take over a conversation from your dashboard, reply yourself and switch back to AI replies.",
      bg: "bg-gradient-to-br from-red-200 to-red-100",
    },
  ];

  return (
    <div className="min-h-screen bg-gradient-to-b from-white to-gray-50">
      {/* Navigation */}
      <Header activeList={{ features: true }} />

      <div className="pt-24 pb-16 px-4">
        <header className="max-w-4xl mx-auto text-center mb-16">
          <h1 className="text-5xl font-extrabold leading-tight">
            Explore Our Platform Features
          </h1>
          <p className="mt-4 text-lg text-gray-600">
            Unlock powerful capabilities designed to enhance your conversational
            AI experience.
          </p>
        </header>
        <FeaturesList features={features} />
      </div>
      <Footer />
    </div>
  );
}
