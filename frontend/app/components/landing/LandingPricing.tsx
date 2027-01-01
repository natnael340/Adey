import React from "react";
import { api } from "../Api";
import { PlanType } from "../../types/types";
import Button from "../brand/Button";

const number = (n: number) => new Intl.NumberFormat("en-US").format(n);

// Signup assigns Basic yearly in adey_apps/users/signals.py.
async function signupPlan(): Promise<PlanType | undefined> {
  try {
    const { data } = await api.get<PlanType[] | { results: PlanType[] }>("plans/", {
      params: { period: "yearly" },
    });
    const plans = Array.isArray(data) ? data : data.results;
    return plans.find((plan) => plan.name === "Basic" && plan.period === "yearly");
  } catch {
    return undefined;
  }
}

export default async function LandingPricing() {
  const plan = await signupPlan();
  if (!plan) return null;

  return (
    <section
      id="pricing"
      aria-labelledby="pricing-title"
      className="mx-auto max-w-[60rem] py-16 sm:py-24 lg:py-32"
    >
      <h2
        id="pricing-title"
        className="reveal text-balance text-center text-4xl font-extrabold leading-[1.05] tracking-[-0.03em] lg:text-5xl"
      >
        Your starting plan
      </h2>
      <div className="reveal mx-auto mt-12 flex max-w-md flex-col gap-5 rounded-[1.25rem] border-2 border-adey-highland p-8 lg:mt-16">
        <h3 className="text-[1.375rem] font-bold">{plan.name}</h3>
        <p className="text-5xl font-extrabold tracking-[-0.02em]">
          ${number(Number(plan.price))}
          <span className="text-base font-medium tracking-normal text-adey-seed/80"> / year</span>
        </p>
        <p>
          Adey pauses AI replies after {number(plan.max_request_per_month)} incoming messages
          per calendar month across your account. Preview messages and customer messages during
          takeover count too. After the limit, Adey saves new messages and hands the chat to
          your team. You can reply from Messages in your dashboard.
        </p>
        <Button href="/auth/signup" variant="primary">
          Create your assistant
        </Button>
      </div>
    </section>
  );
}
