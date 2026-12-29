import Image from "next/image";
import { Separator } from "@/components/ui/separator";

const Footer = () => {
  return (
    <footer className="bg-[#E0C06F] text-gray-900 py-12">
      <div className="max-w-6xl mx-auto px-6 grid grid-cols-1 md:grid-cols-3 gap-8">
        <div className="flex items-center gap-2 self-start">
          <Image
            src="/adey_logo.png"
            width={32}
            height={32}
            className="w-8 h-8"
            alt="Adey Logo"
          />
          <h2 className="text-2xl font-bold">Adey</h2>
        </div>

        {/* Navigation links */}
        <div>
          <h3 className="font-semibold mb-4">Product</h3>
          <ul className="space-y-2 text-sm">
            <li>
              <a href="/features" className="hover:text-gray-700">
                Features
              </a>
            </li>
            <li>
              <a href="/#pricing" className="hover:text-gray-700">
                Pricing
              </a>
            </li>
          </ul>
        </div>

        <div>
          <h3 className="font-semibold mb-4">Legal</h3>
          <ul className="space-y-2 text-sm">
            <li>
              <a href="/tos" className="hover:text-gray-700">
                Terms of Service
              </a>
            </li>
            <li>
              <a href="/privacy" className="hover:text-gray-700">
                Privacy Policy
              </a>
            </li>
          </ul>
        </div>
      </div>

      <Separator className="my-8 border-[#F2DA85]" />

      <div className="max-w-6xl mx-auto px-6 text-center text-xs text-gray-600">
        © {new Date().getFullYear()} Adey. All rights reserved.
      </div>
    </footer>
  );
};

export default Footer;
