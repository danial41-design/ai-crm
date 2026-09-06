"use client";

import "./landing.css";
import "./parts.css";
import "./sections.css";

import { Nav } from "./Nav";
import { Hero } from "./Hero";
import { FlowStory } from "./FlowStory";
import { Autopilot } from "./Autopilot";
import { Knowledge } from "./Knowledge";
import { Pipeline } from "./Pipeline";
import { HumanAI } from "./HumanAI";
import { Omnichannel } from "./Omnichannel";
import { CRMModules } from "./CRMModules";
import { Architecture } from "./Architecture";
import { AIModels } from "./AIModels";
import { TechStack } from "./TechStack";
import { FinalCTA } from "./FinalCTA";
import { Footer } from "./Footer";

/** A hairline the cyan point travels down, tying one section to the next. */
function Link() {
  return (
    <div className="if-link" aria-hidden="true">
      <i />
    </div>
  );
}

export function LandingPage() {
  return (
    <div className="iflow">
      <Nav />
      <main>
        <Hero />
        <FlowStory />
        <Autopilot />
        <Link />
        <Knowledge />
        <Pipeline />
        <Link />
        <HumanAI />
        <Omnichannel />
        <CRMModules />
        <Architecture />
        <AIModels />
        <TechStack />
        <FinalCTA />
      </main>
      <Footer />
    </div>
  );
}
