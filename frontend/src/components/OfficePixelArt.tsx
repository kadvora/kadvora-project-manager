import { memo, useEffect, useRef, useState } from "react";
import { OFFICE_ROOM_PLAQUES, useI18n, type RoomPlaqueId } from "../i18n";
import type { AgentAppearance, DayPhase, ProviderTheme } from "../officeData";
import {
  ACCOUNTANT_NPC_POS,
  CORRIDOR_Y,
  DESK_BAYS,
  DIRECTOR_SLOT,
  LOUNGE_SLOTS,
  MEETING_CHAIRS,
  OFFICE_H,
  OFFICE_W,
  QA_NPC_POS,
  QA_SLOTS,
  RECRUITER_NPC_POS,
  SECURITY_NPC_POS,
  SECURITY_SLOTS,
  type Point,
} from "../officeLayout";
import type { OfficeHotspotKind } from "./OfficePopupModal";

export {
  CORRIDOR_Y,
  DESK_BAYS,
  DIRECTOR_SLOT,
  LOUNGE_SLOTS,
  MEETING_CHAIRS,
  OFFICE_H,
  OFFICE_W,
  QA_SLOTS,
  SECURITY_SLOTS,
  type Point,
};

/** Polished 16-bit Stardew/RPG chibi character sprite with role outfits, unique hair/skin, eye blink & typing hands */
export const PixelChibi = memo(function PixelChibi({
  theme,
  appearance,
  walking,
  stepPhase,
  facing,
  working,
  inLounge,
  isError,
  isMeeting,
  hovered,
}: {
  theme: ProviderTheme;
  appearance?: AgentAppearance;
  walking: boolean;
  stepPhase: number;
  facing: "left" | "right";
  working: boolean;
  inLounge: boolean;
  isError: boolean;
  isMeeting: boolean;
  hovered: boolean;
}) {
  const flip = facing === "left" ? "scale(-1, 1)" : "scale(1, 1)";
  const stepFrame = walking ? Math.floor(stepPhase) % 2 : 0;
  const leftLegY = walking ? (stepFrame === 0 ? 15 : 12) : 15;
  const rightLegY = walking ? (stepFrame === 0 ? 12 : 15) : 15;
  const walkBounceY = walking ? (stepFrame === 0 ? 0 : -1.5) : 0;
  const bobClass = !walking && working ? "anim-typing" : !walking && inLounge ? "anim-chill" : "";

  const outfit = appearance?.outfit ?? "developer";
  const topColor = appearance?.topColor ?? theme.hoodie;
  const topShade = appearance?.topShade ?? theme.hoodieShade;
  const shirtColor = appearance?.shirtColor ?? "#f8fafc";
  const pantsColor = appearance?.pantsColor ?? "#1e293b";
  const shoeColor = appearance?.shoeColor ?? "#e2e8f0";
  const hairStyle = appearance?.hairStyle ?? "short";
  const hairColor = appearance?.hairColor ?? theme.hair;
  const hairHighlight = appearance?.hairHighlight ?? "#ffffff";
  const skin = appearance?.skin ?? theme.skin;
  const facialFeature = appearance?.facialFeature ?? "none";
  const accessory = appearance?.accessory ?? theme.accessory;
  const badgeAccent = appearance?.badgeAccent ?? theme.accent;

  return (
    <g>
      {walking && (
        <g transform={`translate(${facing === "right" ? -19 : 15}, 18)`}>
          <g className="anim-dust">
            <rect x="0" y="0" width="5" height="4" fill="#cbd5e1" opacity="0.65" />
            <rect x="4" y="-3" width="3" height="3" fill="#e2e8f0" opacity="0.5" />
          </g>
        </g>
      )}

      <rect x="-15" y="19" width="30" height="4" fill="rgba(2,6,23,0.65)" />
      <rect x="-11" y="22" width="22" height="2" fill="rgba(2,6,23,0.4)" />

      {(hovered || working || isMeeting || isError) && (
        <rect
          x="-20"
          y="17"
          width="40"
          height="9"
          fill={hovered ? "rgba(255,255,255,0.06)" : "none"}
          stroke={isError ? "#f43f5e" : isMeeting ? "#818cf8" : theme.accent}
          strokeWidth="2"
          strokeDasharray={hovered ? undefined : "4 2"}
        />
      )}

      <g transform={`translate(0, ${walkBounceY}) ${flip}`}>
        <g className={bobClass}>
          {/* Back hair layers (rendered behind head/body) */}
          {hairStyle === "ponytail" && (
            <g>
              <rect x="-16" y="-17" width="6" height="12" fill="#0f172a" />
              <rect x="-15" y="-16" width="4.5" height="10" fill={hairColor} />
              <rect x="-14" y="-15" width="2" height="4" fill={hairHighlight} opacity="0.45" />
              <rect x="-13" y="-16" width="2.5" height="2" fill={badgeAccent} />
            </g>
          )}
          {hairStyle === "long_wavy" && (
            <g>
              <rect x="-14.5" y="-18" width="29" height="27" fill="#0f172a" />
              <rect x="-13.5" y="-17" width="27" height="25" fill={hairColor} />
              <rect x="-15.5" y="-6" width="4" height="13" fill="#0f172a" />
              <rect x="-14.5" y="-5" width="3.5" height="11" fill={hairColor} />
              <rect x="11.5" y="-6" width="4" height="13" fill="#0f172a" />
              <rect x="11" y="-5" width="3.5" height="11" fill={hairColor} />
              <rect x="-13" y="-3" width="1.8" height="5" fill={hairHighlight} opacity="0.42" />
              <rect x="11.2" y="0" width="1.8" height="5" fill={hairHighlight} opacity="0.42" />
            </g>
          )}

          {/* Legs & Sneakers */}
          <rect x="-8" y={leftLegY} width="6" height="6" fill={pantsColor} />
          <rect x="-7" y={leftLegY} width="2" height="4" fill="#ffffff" opacity="0.12" />
          <rect x="-9" y={leftLegY + 4} width="7" height="3" fill="#0f172a" />
          <rect x="-8" y={leftLegY + 6} width="6" height="1.5" fill={shoeColor} />

          <rect x="2" y={rightLegY} width="6" height="6" fill={pantsColor} />
          <rect x="3" y={rightLegY} width="2" height="4" fill="#ffffff" opacity="0.12" />
          <rect x="2" y={rightLegY + 4} width="7" height="3" fill="#0f172a" />
          <rect x="2" y={rightLegY + 6} width="6" height="1.5" fill={shoeColor} />

          {/* Torso base */}
          <rect x="-11" y="-1" width="22" height="17" fill="#0f172a" />
          <rect x="-12" y="1" width="24" height="14" fill="#0f172a" />
          <rect x="-10" y="1" width="20" height="14" fill={topColor} />
          <rect x="-10" y="1" width="20" height="3" fill="#ffffff" opacity="0.14" />
          <rect x="-10" y="11" width="20" height="4" fill={topShade} />

          {/* Role-specific outfit details */}
          {outfit === "executive" && (
            <>
              {/* Crisp white shirt V + Forge Gold tie + lapel pin */}
              <rect x="-4" y="1" width="8" height="11" fill={shirtColor} />
              <rect x="-1.2" y="2" width="2.4" height="9" fill="#f59e0b" />
              <rect x="-2" y="1.5" width="4" height="2" fill="#d97706" />
              <rect x="-7" y="2" width="3" height="6" fill="#3f3f46" />
              <rect x="4" y="2" width="3" height="6" fill="#3f3f46" />
              <rect x="5" y="4" width="2.2" height="2.2" fill="#fbbf24" />
            </>
          )}

          {outfit === "qa_lab" && (
            <>
              {/* White QA lab coat open over cyan/teal knit + green verification badge */}
              <rect x="-4" y="1" width="8" height="14" fill={shirtColor} />
              <rect x="-4" y="11" width="8" height="4" fill="#0f172a" opacity="0.22" />
              <rect x="-9" y="8" width="4" height="4" fill="#cbd5e1" />
              <rect x="5" y="3" width="3.5" height="3.5" fill="#10b981" stroke="#0f172a" strokeWidth="0.8" />
              <rect x="6" y="4" width="1.5" height="1.5" fill="#ecfdf5" />
            </>
          )}

          {outfit === "security_soc" && (
            <>
              {/* Tactical vest + crimson core + gold shield emblem */}
              <rect x="-4" y="1" width="8" height="12" fill={shirtColor} />
              <rect x="-9" y="9" width="18" height="2.5" fill="#0f172a" opacity="0.45" />
              <rect x="3" y="3" width="4.5" height="5" fill="#f59e0b" stroke="#0f172a" strokeWidth="0.9" />
              <rect x="4.3" y="4.5" width="2" height="2" fill="#fef3c7" />
            </>
          )}

          {outfit === "infra_vest" && (
            <>
              {/* High-vis DevOps utility vest with reflective amber bands */}
              <rect x="-10" y="5" width="20" height="2.2" fill={shirtColor} />
              <rect x="-10" y="9" width="20" height="2.2" fill={shirtColor} />
              <rect x="-2" y="1" width="4" height="14" fill="#111827" />
              <rect x="4.5" y="2" width="3" height="2" fill={badgeAccent} />
            </>
          )}

          {outfit === "architect" && (
            <>
              {/* High-collar turtleneck + geometric blueprint lanyard badge */}
              <rect x="-6" y="-1" width="12" height="3.5" fill={topShade} />
              <rect x="-1" y="2" width="2" height="6" fill={shirtColor} />
              <rect x="-3" y="7" width="6" height="4.5" fill="#f8fafc" stroke="#0f172a" strokeWidth="0.9" />
              <rect x="-2" y="8.2" width="4" height="2" fill={shirtColor} />
            </>
          )}

          {outfit === "creative" && (
            <>
              {/* Open cardigan over light tee + artistic lapel pin */}
              <rect x="-4" y="1" width="8" height="13" fill={shirtColor} />
              <rect x="-3" y="4" width="6" height="2" fill={badgeAccent} opacity="0.85" />
              <rect x="-7.5" y="4" width="2" height="2" fill="#fef08a" />
              <rect x="5.5" y="8" width="2" height="2" fill="#fef08a" />
            </>
          )}

          {outfit === "developer" && (
            <>
              {/* Classic developer hoodie with drawstrings, pocket & provider lapel pin */}
              <rect x="-6" y="0" width="12" height="3" fill={topShade} />
              <rect x="-6" y="9" width="12" height="5" fill="#0f172a" opacity="0.24" />
              <rect x="-5" y="9" width="10" height="1" fill="#ffffff" opacity="0.14" />
              <rect x="-3" y="2" width="1.8" height="5.5" fill="#f8fafc" opacity="0.88" />
              <rect x="1.2" y="2" width="1.8" height="5.5" fill="#f8fafc" opacity="0.88" />
              <rect x="-3" y="7" width="1.8" height="1.2" fill={badgeAccent} />
              <rect x="1.2" y="7" width="1.8" height="1.2" fill={badgeAccent} />
            </>
          )}

          {outfit === "jacket_open" && (
            <>
              {/* Open zip/bomber jacket over contrasting tee + lapels & metallic zipper */}
              <rect x="-4.5" y="1" width="9" height="14" fill={shirtColor} />
              <rect x="-4.5" y="11.5" width="9" height="3.5" fill="#0f172a" opacity="0.16" />
              <rect x="-3" y="5" width="6" height="1.8" fill={badgeAccent} opacity="0.9" />
              <rect x="-6.5" y="1" width="2.2" height="5" fill={topShade} />
              <rect x="4.3" y="1" width="2.2" height="5" fill={topShade} />
              <rect x="-4.8" y="2" width="1" height="12" fill="#cbd5e1" opacity="0.85" />
              <rect x="3.8" y="2" width="1" height="12" fill="#cbd5e1" opacity="0.85" />
              <rect x="3.5" y="6.5" width="1.8" height="2" fill="#f8fafc" />
              <rect x="-9" y="9" width="3.5" height="3.5" fill="#0f172a" opacity="0.25" />
              <rect x="5.5" y="9" width="3.5" height="3.5" fill="#0f172a" opacity="0.25" />
            </>
          )}

          {outfit === "striped_sweater" && (
            <>
              {/* Knit horizontal-striped sweater with crew collar & ribbed hem */}
              <rect x="-6" y="0.5" width="12" height="2.2" fill={topShade} />
              <rect x="-10" y="4.2" width="20" height="2" fill={shirtColor} opacity="0.92" />
              <rect x="-10" y="6.2" width="20" height="0.9" fill={badgeAccent} opacity="0.8" />
              <rect x="-10" y="8.2" width="20" height="2" fill={shirtColor} opacity="0.92" />
              <rect x="-10" y="12.5" width="20" height="2.5" fill={topShade} />
              <rect x="-7" y="12.5" width="1" height="2.5" fill="#0f172a" opacity="0.25" />
              <rect x="-2" y="12.5" width="1" height="2.5" fill="#0f172a" opacity="0.25" />
              <rect x="3" y="12.5" width="1" height="2.5" fill="#0f172a" opacity="0.25" />
              <rect x="7" y="12.5" width="1" height="2.5" fill="#0f172a" opacity="0.25" />
            </>
          )}

          {outfit === "collar_shirt" && (
            <>
              {/* Casual button-up shirt with crisp white V-collar & pocket with pens */}
              <rect x="-5.5" y="0.5" width="4" height="3" fill="#f8fafc" />
              <rect x="1.5" y="0.5" width="4" height="3" fill="#f8fafc" />
              <rect x="-2" y="1" width="4" height="3.2" fill="#e2e8f0" />
              <rect x="-1.2" y="1" width="2.4" height="2" fill={skin} opacity="0.9" />
              <rect x="-0.8" y="4" width="1.6" height="10.5" fill="#0f172a" opacity="0.18" />
              <rect x="-0.6" y="5.5" width="1.2" height="1.2" fill="#f8fafc" />
              <rect x="-0.6" y="8.5" width="1.2" height="1.2" fill="#f8fafc" />
              <rect x="-0.6" y="11.5" width="1.2" height="1.2" fill="#f8fafc" />
              <rect x="3.2" y="5.5" width="5" height="4.5" fill={topShade} stroke="#0f172a" strokeWidth="0.6" />
              <rect x="3.7" y="5.5" width="4" height="1" fill="#ffffff" opacity="0.22" />
              <rect x="4.5" y="3.2" width="1.2" height="3" fill="#fbbf24" />
              <rect x="4.5" y="2.4" width="1.2" height="1" fill="#ef4444" />
              <rect x="6.4" y="3.8" width="1.1" height="2.4" fill="#38bdf8" />
            </>
          )}

          {/* Subtle provider badge dot on right shoulder/chest so provider stays recognizable */}
          <rect x="-8.5" y="2.5" width="2.6" height="2.6" fill={theme.accent} stroke="#0f172a" strokeWidth="0.7" />

          {/* Scarf accessory (sits around neck over outfit) */}
          {accessory === "scarf" && (
            <g>
              <rect x="-9.5" y="-1" width="19" height="4" fill="#0f172a" />
              <rect x="-8.5" y="-0.3" width="17" height="2.8" fill={badgeAccent} />
              <rect x="3" y="2.5" width="4" height="6.5" fill={badgeAccent} stroke="#0f172a" strokeWidth="0.9" />
              <rect x="4" y="6" width="2" height="1.2" fill="#f8fafc" opacity="0.7" />
            </g>
          )}

          {/* Typing hands */}
          <g className={working && !walking ? "anim-hand-l" : ""}>
            <rect x="-15" y={working ? 2 : 3} width="5" height="9" fill="#0f172a" />
            <rect x="-14" y={working ? 3 : 4} width="3.5" height="6" fill={topColor} />
            <rect x="-14" y={working ? 3 : 4} width="3.5" height="2" fill="#ffffff" opacity="0.14" />
            <rect x="-14" y={working ? 8.5 : 9.5} width="3.5" height="2.5" fill={skin} />
          </g>

          <g className={working && !walking ? "anim-hand-r" : ""}>
            <rect x="10" y={working ? 2 : 3} width="5" height="9" fill="#0f172a" />
            <rect x="10.5" y={working ? 3 : 4} width="3.5" height="6" fill={topColor} />
            <rect x="10.5" y={working ? 3 : 4} width="3.5" height="2" fill="#ffffff" opacity="0.14" />
            <rect x="10.5" y={working ? 8.5 : 9.5} width="3.5" height="2.5" fill={skin} />
          </g>

          {/* Head */}
          <rect x="-11" y="-24" width="22" height="24" fill="#0f172a" />
          <rect x="-13" y="-22" width="26" height="20" fill="#0f172a" />
          <rect x="-12" y="-14" width="2" height="4" fill={skin} />
          <rect x="10" y="-14" width="2" height="4" fill={skin} />
          <rect x="-10" y="-22" width="20" height="19" fill={skin} />
          <rect x="-10" y="-5" width="20" height="2" fill="#0f172a" opacity="0.08" />

          {/* 12 Distinct 16-bit Hair Styles */}
          {hairStyle === "short" && (
            <g>
              <rect x="-11" y="-24" width="22" height="8" fill={hairColor} />
              <rect x="-8" y="-26" width="16" height="3" fill={hairColor} />
              <rect x="-12" y="-21" width="3" height="10" fill={hairColor} />
              <rect x="9" y="-21" width="3" height="10" fill={hairColor} />
              <rect x="-9" y="-17" width="4" height="3" fill={hairColor} />
              <rect x="-2" y="-17" width="5" height="2.5" fill={hairColor} />
              <rect x="5" y="-17" width="4" height="3" fill={hairColor} />
              <rect x="-6" y="-23" width="4" height="2" fill={hairHighlight} opacity="0.45" />
            </g>
          )}

          {hairStyle === "spiky" && (
            <g>
              <rect x="-11" y="-24" width="22" height="7" fill={hairColor} />
              <rect x="-10" y="-28" width="4" height="5" fill={hairColor} />
              <rect x="-4" y="-29" width="5" height="6" fill={hairColor} />
              <rect x="3" y="-28" width="5" height="5" fill={hairColor} />
              <rect x="-12" y="-21" width="3" height="8" fill={hairColor} />
              <rect x="9" y="-21" width="3" height="8" fill={hairColor} />
              <rect x="-7" y="-18" width="4" height="3" fill={hairColor} />
              <rect x="2" y="-18" width="5" height="3" fill={hairColor} />
              <rect x="-3" y="-26" width="3" height="2" fill={hairHighlight} opacity="0.5" />
            </g>
          )}

          {hairStyle === "bob" && (
            <g>
              <rect x="-11" y="-24" width="22" height="8" fill={hairColor} />
              <rect x="-9" y="-26" width="18" height="3" fill={hairColor} />
              <rect x="-13" y="-21" width="4" height="16" fill={hairColor} />
              <rect x="9" y="-21" width="4" height="16" fill={hairColor} />
              <rect x="-9" y="-17" width="18" height="2.2" fill={hairColor} />
              <rect x="-6" y="-23" width="6" height="2" fill={hairHighlight} opacity="0.48" />
            </g>
          )}

          {hairStyle === "ponytail" && (
            <g>
              <rect x="-11" y="-24" width="22" height="8" fill={hairColor} />
              <rect x="-8" y="-26" width="16" height="3" fill={hairColor} />
              <rect x="-12" y="-21" width="3" height="10" fill={hairColor} />
              <rect x="9" y="-21" width="3" height="10" fill={hairColor} />
              <rect x="-8" y="-17" width="6" height="2.5" fill={hairColor} />
              <rect x="3" y="-17" width="5" height="2.5" fill={hairColor} />
              <rect x="-4" y="-23" width="5" height="2" fill={hairHighlight} opacity="0.45" />
            </g>
          )}

          {hairStyle === "curly" && (
            <g>
              <rect x="-12" y="-26" width="24" height="9" fill={hairColor} />
              <rect x="-9" y="-28" width="7" height="4" fill={hairColor} />
              <rect x="1" y="-28" width="8" height="4" fill={hairColor} />
              <rect x="-13.5" y="-22" width="4" height="13" fill={hairColor} />
              <rect x="9.5" y="-22" width="4" height="13" fill={hairColor} />
              <rect x="-9" y="-18" width="5" height="3" fill={hairColor} />
              <rect x="-1" y="-18" width="5" height="3" fill={hairColor} />
              <rect x="5" y="-18" width="4" height="3" fill={hairColor} />
              <rect x="-7" y="-25" width="3" height="2" fill={hairHighlight} opacity="0.45" />
              <rect x="3" y="-25" width="3" height="2" fill={hairHighlight} opacity="0.45" />
            </g>
          )}

          {hairStyle === "sidepart" && (
            <g>
              <rect x="-11" y="-24" width="22" height="7" fill={hairColor} />
              <rect x="-9" y="-26.5" width="14" height="3.5" fill={hairColor} />
              <rect x="5" y="-25" width="5" height="2" fill={hairColor} />
              <rect x="-12" y="-21" width="3" height="9" fill={hairColor} />
              <rect x="9" y="-21" width="3" height="9" fill={hairColor} />
              <rect x="-9" y="-18" width="11" height="3" fill={hairColor} />
              <rect x="-7" y="-23.5" width="6" height="2" fill={hairHighlight} opacity="0.5" />
            </g>
          )}

          {hairStyle === "bun" && (
            <g>
              {/* High topknot bun + scrunchie */}
              <rect x="-5" y="-31" width="10" height="7" fill="#0f172a" />
              <rect x="-4" y="-30" width="8" height="5.5" fill={hairColor} />
              <rect x="-2.5" y="-29.2" width="3.5" height="1.8" fill={hairHighlight} opacity="0.55" />
              <rect x="-4.5" y="-25.2" width="9" height="1.8" fill={badgeAccent} />
              {/* Pulled-back crown & soft side locks */}
              <rect x="-11" y="-24" width="22" height="7.5" fill={hairColor} />
              <rect x="-8.5" y="-25.5" width="17" height="2.5" fill={hairColor} />
              <rect x="-12" y="-21" width="3" height="10" fill={hairColor} />
              <rect x="9" y="-21" width="3" height="10" fill={hairColor} />
              <rect x="-9" y="-17.5" width="4" height="2.5" fill={hairColor} />
              <rect x="5" y="-17.5" width="4" height="2.5" fill={hairColor} />
              <rect x="-5" y="-23" width="5" height="1.8" fill={hairHighlight} opacity="0.42" />
            </g>
          )}

          {hairStyle === "long_wavy" && (
            <g>
              <rect x="-11" y="-24.5" width="22" height="8" fill={hairColor} />
              <rect x="-9" y="-26.5" width="18" height="3" fill={hairColor} />
              <rect x="-13" y="-21" width="4" height="16" fill={hairColor} />
              <rect x="9" y="-21" width="4" height="16" fill={hairColor} />
              <rect x="-9.5" y="-17.5" width="7" height="3" fill={hairColor} />
              <rect x="2.5" y="-17.5" width="7" height="3" fill={hairColor} />
              <rect x="-6.5" y="-23.5" width="5.5" height="2" fill={hairHighlight} opacity="0.48" />
              <rect x="2" y="-23.5" width="4" height="2" fill={hairHighlight} opacity="0.38" />
            </g>
          )}

          {hairStyle === "mohawk" && (
            <g>
              {/* Closely buzzed sides + bold central crest */}
              <rect x="-11" y="-22" width="3" height="6" fill={hairColor} opacity="0.32" />
              <rect x="8" y="-22" width="3" height="6" fill={hairColor} opacity="0.32" />
              <rect x="-4.5" y="-30.5" width="9" height="13" fill="#0f172a" />
              <rect x="-3.5" y="-29.5" width="7" height="12.5" fill={hairColor} />
              <rect x="-2.5" y="-31.5" width="5" height="3" fill={hairColor} />
              <rect x="-1.5" y="-29" width="2.5" height="8" fill={hairHighlight} opacity="0.58" />
              <rect x="-2.5" y="-18" width="5" height="2" fill={hairColor} />
            </g>
          )}

          {hairStyle === "bald_shine" && (
            <g>
              {/* Smooth bare scalp with gentle 16-bit specular highlight */}
              <rect x="-9" y="-22.6" width="18" height="1.8" fill={skin} />
              <rect x="-6.5" y="-21" width="4.5" height="1.8" fill="#ffffff" opacity="0.65" />
              <rect x="-5.5" y="-19.2" width="2" height="1.2" fill="#ffffff" opacity="0.45" />
              <rect x="-8" y="-19.8" width="1.2" height="1.2" fill="#ffffff" opacity="0.4" />
            </g>
          )}

          {hairStyle === "twin_buns" && (
            <g>
              {/* Symmetrical high space buns + ties */}
              <rect x="-13.5" y="-29.5" width="7.5" height="7" fill="#0f172a" />
              <rect x="-12.5" y="-28.5" width="5.5" height="5.2" fill={hairColor} />
              <rect x="-11.5" y="-27.8" width="2.5" height="1.6" fill={hairHighlight} opacity="0.52" />
              <rect x="-11.5" y="-23.5" width="5" height="1.6" fill={badgeAccent} />

              <rect x="6" y="-29.5" width="7.5" height="7" fill="#0f172a" />
              <rect x="7" y="-28.5" width="5.5" height="5.2" fill={hairColor} />
              <rect x="8" y="-27.8" width="2.5" height="1.6" fill={hairHighlight} opacity="0.52" />
              <rect x="6.5" y="-23.5" width="5" height="1.6" fill={badgeAccent} />

              <rect x="-11" y="-24" width="22" height="7.5" fill={hairColor} />
              <rect x="-8" y="-25.5" width="16" height="2" fill={hairColor} />
              <rect x="-12" y="-21" width="3" height="11" fill={hairColor} />
              <rect x="9" y="-21" width="3" height="11" fill={hairColor} />
              <rect x="-9" y="-17.5" width="7.5" height="2.8" fill={hairColor} />
              <rect x="1.5" y="-17.5" width="7.5" height="2.8" fill={hairColor} />
              <rect x="-4" y="-23" width="3.5" height="1.8" fill={hairHighlight} opacity="0.45" />
            </g>
          )}

          {hairStyle === "swept_bangs" && (
            <g>
              <rect x="-11" y="-24.5" width="22" height="7.5" fill={hairColor} />
              <rect x="-9" y="-26.5" width="17" height="3" fill={hairColor} />
              <rect x="-12.5" y="-21" width="3.5" height="13" fill={hairColor} />
              <rect x="9" y="-21" width="3.5" height="9" fill={hairColor} />
              {/* Asymmetric long diagonal side-swept fringe */}
              <rect x="-10" y="-18" width="15" height="2.4" fill={hairColor} />
              <rect x="-10" y="-15.8" width="9" height="2.2" fill={hairColor} />
              <rect x="-10" y="-13.8" width="4" height="2" fill={hairColor} />
              <rect x="-6.5" y="-23" width="7" height="2" fill={hairHighlight} opacity="0.52" />
              <rect x="-8" y="-17.2" width="5" height="1.2" fill={hairHighlight} opacity="0.32" />
            </g>
          )}

          {/* Blinking eyes */}
          <g className="anim-blink">
            <rect x="-6.5" y="-13.5" width="3.5" height="4.5" fill="#0f172a" />
            <rect x="3" y="-13.5" width="3.5" height="4.5" fill="#0f172a" />
            <rect x="-5.5" y="-13" width="1.5" height="1.5" fill="#ffffff" />
            <rect x="4" y="-13" width="1.5" height="1.5" fill="#ffffff" />
            <rect x="-4" y="-10" width="1" height="1" fill="#93c5fd" opacity="0.7" />
            <rect x="5.5" y="-10" width="1" height="1" fill="#93c5fd" opacity="0.7" />
          </g>

          {/* Facial features (6 variants; subtle cheeks only on none so beard/mustache/freckles read crisp) */}
          {facialFeature === "none" && (
            <>
              <rect x="-9.5" y="-9" width="3" height="1.8" fill="#fda4af" opacity="0.24" />
              <rect x="6.5" y="-9" width="3" height="1.8" fill="#fda4af" opacity="0.24" />
            </>
          )}

          {facialFeature === "blush" && (
            <g>
              <rect x="-9.5" y="-9.2" width="3.5" height="2.2" fill="#fb7185" opacity="0.82" />
              <rect x="6" y="-9.2" width="3.5" height="2.2" fill="#fb7185" opacity="0.82" />
              <rect x="-8.5" y="-8.7" width="1.2" height="1" fill="#ffe4e6" opacity="0.7" />
              <rect x="7.3" y="-8.7" width="1.2" height="1" fill="#ffe4e6" opacity="0.7" />
            </g>
          )}

          {facialFeature === "freckles" && (
            <g fill="#9a3412" opacity="0.74">
              <rect x="-8.8" y="-8.8" width="1.2" height="1.2" />
              <rect x="-6.6" y="-8.2" width="1.2" height="1.2" />
              <rect x="-7.8" y="-7.2" width="1.2" height="1.2" />
              <rect x="7.6" y="-8.8" width="1.2" height="1.2" />
              <rect x="5.4" y="-8.2" width="1.2" height="1.2" />
              <rect x="6.6" y="-7.2" width="1.2" height="1.2" />
            </g>
          )}

          {facialFeature === "beard" && (
            <g>
              {/* Full fitted jaw/chin beard framing mouth cleanly without obscuring eyes */}
              <rect x="-10" y="-8.8" width="2.8" height="6.2" fill={hairColor} />
              <rect x="7.2" y="-8.8" width="2.8" height="6.2" fill={hairColor} />
              <rect x="-8" y="-7.2" width="5" height="4.8" fill={hairColor} />
              <rect x="3" y="-7.2" width="5" height="4.8" fill={hairColor} />
              <rect x="-5.5" y="-8.5" width="11" height="1.5" fill={hairColor} />
              <rect x="-9" y="-5.3" width="18" height="3.1" fill={hairColor} />
              <rect x="-6.5" y="-2.6" width="13" height="1.4" fill={hairColor} />
              <rect x="-3" y="-4.3" width="4" height="1" fill={hairHighlight} opacity="0.45" />
              <rect x="-7.5" y="-6.2" width="1.5" height="2" fill={hairHighlight} opacity="0.35" />
            </g>
          )}

          {facialFeature === "goatee" && (
            <g>
              <rect x="-3.4" y="-5.4" width="6.8" height="2.8" fill={hairColor} />
              <rect x="-2.2" y="-3.2" width="4.4" height="1.6" fill={hairColor} />
              <rect x="-1.2" y="-4.7" width="2.4" height="1" fill={hairHighlight} opacity="0.38" />
            </g>
          )}

          {facialFeature === "mustache" && (
            <g>
              <rect x="-4.5" y="-8.6" width="9" height="1.7" fill={hairColor} />
              <rect x="-5.5" y="-7.8" width="2.2" height="1.5" fill={hairColor} />
              <rect x="3.3" y="-7.8" width="2.2" height="1.5" fill={hairColor} />
              <rect x="-2.5" y="-8.4" width="2.2" height="0.8" fill={hairHighlight} opacity="0.42" />
            </g>
          )}

          {isError ? (
            <rect x="-1.5" y="-7.2" width="3" height="2.5" fill="#991b1b" />
          ) : inLounge ? (
            <>
              <rect x="-2.5" y="-7" width="5" height="1.5" fill="#7c2d12" />
              <rect x="-3" y="-8" width="1.2" height="1.2" fill="#7c2d12" />
              <rect x="1.8" y="-8" width="1.2" height="1.2" fill="#7c2d12" />
            </>
          ) : (
            <rect x="-2" y="-7" width="4" height="1.5" fill="#7c2d12" />
          )}

          {/* Accessories (13 variants including scarf above) */}
          {accessory === "crown" && (
            <g>
              <rect x="-7" y="-29" width="14" height="4" fill="#0f172a" />
              <rect x="-6" y="-28.5" width="12" height="3" fill="#f59e0b" />
              <rect x="-6" y="-31" width="2.5" height="3" fill="#fbbf24" />
              <rect x="-1.2" y="-32" width="2.4" height="4" fill="#fde047" />
              <rect x="3.5" y="-31" width="2.5" height="3" fill="#fbbf24" />
              <rect x="-0.8" y="-27.8" width="1.6" height="1.6" fill="#ef4444" />
            </g>
          )}
          {accessory === "glasses" && (
            <g>
              <rect x="-8.5" y="-14.5" width="6.5" height="5.5" fill="#38bdf8" opacity="0.14" stroke="#0f172a" strokeWidth="1.4" />
              <rect x="2" y="-14.5" width="6.5" height="5.5" fill="#38bdf8" opacity="0.14" stroke="#0f172a" strokeWidth="1.4" />
              <rect x="-2" y="-12.5" width="4" height="1.5" fill="#0f172a" />
              <rect x="-7.5" y="-13.5" width="2" height="1" fill="#ffffff" opacity="0.65" />
              <rect x="3" y="-13.5" width="2" height="1" fill="#ffffff" opacity="0.65" />
            </g>
          )}
          {accessory === "round_glasses" && (
            <g>
              <rect x="-8.5" y="-14.2" width="6.2" height="5.4" rx="2.5" fill="#22d3ee" opacity="0.16" stroke="#d97706" strokeWidth="1.3" />
              <rect x="2.3" y="-14.2" width="6.2" height="5.4" rx="2.5" fill="#22d3ee" opacity="0.16" stroke="#d97706" strokeWidth="1.3" />
              <rect x="-2.3" y="-12" width="4.6" height="1.2" fill="#d97706" />
              <rect x="-7.2" y="-13.2" width="1.6" height="1" fill="#ffffff" opacity="0.65" />
              <rect x="3.6" y="-13.2" width="1.6" height="1" fill="#ffffff" opacity="0.65" />
            </g>
          )}
          {accessory === "sunglasses" && (
            <g>
              <rect x="-9" y="-14.5" width="7.2" height="5.4" fill="#09090b" stroke="#0f172a" strokeWidth="1" />
              <rect x="1.8" y="-14.5" width="7.2" height="5.4" fill="#09090b" stroke="#0f172a" strokeWidth="1" />
              <rect x="-8.2" y="-13.7" width="5.6" height="3.8" fill="#1e293b" />
              <rect x="2.6" y="-13.7" width="5.6" height="3.8" fill="#1e293b" />
              <rect x="-1.8" y="-13.2" width="3.6" height="1.6" fill="#09090b" />
              {/* Diagonal glass reflections */}
              <rect x="-7.4" y="-13.2" width="1.6" height="1.2" fill="#f8fafc" opacity="0.82" />
              <rect x="-6" y="-12" width="1.6" height="1.2" fill="#bae6fd" opacity="0.65" />
              <rect x="3.4" y="-13.2" width="1.6" height="1.2" fill="#f8fafc" opacity="0.82" />
              <rect x="4.8" y="-12" width="1.6" height="1.2" fill="#bae6fd" opacity="0.65" />
            </g>
          )}
          {accessory === "headset" && (
            <g>
              <rect x="-14" y="-17" width="3.5" height="8" fill="#0f172a" />
              <rect x="-13.5" y="-16" width="2.5" height="6" fill={badgeAccent} />
              <rect x="10.5" y="-17" width="3.5" height="8" fill="#0f172a" />
              <rect x="11" y="-16" width="2.5" height="6" fill={badgeAccent} />
              <rect x="-11" y="-26.5" width="22" height="2.5" fill="#0f172a" />
              <rect x="-10" y="-26" width="20" height="1.8" fill={badgeAccent} />
              <rect x="-12" y="-10" width="5" height="1.5" fill="#334155" />
              <rect x="-7.5" y="-10.5" width="2" height="2.5" fill={badgeAccent} />
            </g>
          )}
          {accessory === "headphones" && (
            <g>
              {/* Over-ear studio cans with cushioned headband */}
              <rect x="-12" y="-27.5" width="24" height="3.5" fill="#0f172a" />
              <rect x="-11" y="-26.8" width="22" height="2.2" fill="#334155" />
              <rect x="-6" y="-26.8" width="12" height="2.2" fill={badgeAccent} />
              <rect x="-13.5" y="-25" width="2.2" height="8" fill="#0f172a" />
              <rect x="11.3" y="-25" width="2.2" height="8" fill="#0f172a" />
              <rect x="-15.5" y="-18" width="5" height="10" fill="#0f172a" />
              <rect x="-14.5" y="-17" width="3.2" height="8" fill="#475569" />
              <rect x="-13.8" y="-15.5" width="1.8" height="5" fill={badgeAccent} />
              <rect x="10.5" y="-18" width="5" height="10" fill="#0f172a" />
              <rect x="11.3" y="-17" width="3.2" height="8" fill="#475569" />
              <rect x="12" y="-15.5" width="1.8" height="5" fill={badgeAccent} />
            </g>
          )}
          {accessory === "beanie" && (
            <g>
              <rect x="-12" y="-26" width="24" height="7" fill="#0f172a" />
              <rect x="-11" y="-25" width="22" height="5.5" fill={topColor} />
              <rect x="-11" y="-20.5" width="22" height="2" fill={badgeAccent} />
              <rect x="-3.5" y="-29.5" width="7" height="4" fill="#0f172a" />
              <rect x="-2.5" y="-28.5" width="5" height="2.8" fill={badgeAccent} />
            </g>
          )}
          {accessory === "cap" && (
            <g>
              {/* Cap crown + front badge + contrasting forward-projecting brim */}
              <rect x="-12" y="-26.5" width="24" height="7" fill="#0f172a" />
              <rect x="-11" y="-25.5" width="22" height="5.5" fill={topColor} />
              <rect x="-9" y="-27.5" width="18" height="2.5" fill={topColor} />
              <rect x="-1.5" y="-28.5" width="3" height="1.5" fill={badgeAccent} />
              <rect x="-2" y="-24" width="4.5" height="2.5" fill={badgeAccent} />
              <rect x="-11" y="-20.5" width="27" height="3" fill="#0f172a" />
              <rect x="-10" y="-19.8" width="25" height="1.8" fill={topShade} />
              <rect x="4" y="-19.8" width="11" height="1.8" fill={badgeAccent} />
            </g>
          )}
          {accessory === "beret" && (
            <g>
              {/* Jaunty tilted creative artist beret */}
              <rect x="-14" y="-26.5" width="25" height="6.5" fill="#0f172a" />
              <rect x="-13" y="-25.6" width="23" height="5" fill={topColor} />
              <rect x="-11" y="-28" width="18" height="3" fill={topColor} />
              <rect x="-9.5" y="-26.8" width="8" height="1.5" fill="#ffffff" opacity="0.28" />
              <rect x="-11" y="-21.2" width="21" height="1.6" fill="#0f172a" opacity="0.55" />
              <rect x="-2.5" y="-29.8" width="2.2" height="2.2" fill="#0f172a" />
              <rect x="-2" y="-29.3" width="1.2" height="1.5" fill={badgeAccent} />
            </g>
          )}
          {accessory === "visor" && (
            <g>
              <rect x="-9" y="-14.5" width="18" height="4.5" fill="#0f172a" />
              <rect x="-8" y="-13.8" width="16" height="3.2" fill={outfit === "security_soc" ? "#f43f5e" : badgeAccent} opacity="0.86" />
              <rect x="-6" y="-13.2" width="5" height="1" fill="#ffffff" opacity="0.7" />
            </g>
          )}
          {accessory === "headband" && (
            <g>
              {/* Forehead band with side knot & ribbon tails */}
              <rect x="-12" y="-20.5" width="24" height="3.2" fill="#0f172a" />
              <rect x="-11" y="-19.8" width="22" height="2" fill={badgeAccent} />
              <rect x="-8" y="-19.8" width="6" height="1" fill="#ffffff" opacity="0.45" />
              <rect x="-14.5" y="-20.5" width="3" height="3.2" fill="#0f172a" />
              <rect x="-13.8" y="-19.8" width="2" height="2" fill={badgeAccent} />
              <rect x="-15.5" y="-17.5" width="2.5" height="3.5" fill={badgeAccent} stroke="#0f172a" strokeWidth="0.7" />
              <rect x="-13.5" y="-17" width="2" height="2.8" fill={topColor} stroke="#0f172a" strokeWidth="0.7" />
            </g>
          )}

          {inLounge && !walking && (
            <g transform="translate(13.5, 2)">
              <rect x="0" y="0" width="8" height="9" fill="#f8fafc" stroke="#0f172a" strokeWidth="1.5" />
              <rect x="1.5" y="1" width="5" height="2" fill="#78350f" />
              <rect x="8" y="2" width="3" height="5" fill="none" stroke="#f8fafc" strokeWidth="1.5" />
              <rect x="2" y="-4" width="2" height="3" fill="#e2e8f0" className="anim-steam" />
            </g>
          )}
        </g>
      </g>

      {isError && (
        <g transform="translate(17, -31)">
          <g className="anim-alert">
            <rect x="-8" y="-8" width="16" height="16" fill="#ef4444" stroke="#0f172a" strokeWidth="2" />
            <rect x="-1.2" y="-5" width="2.4" height="6" fill="#ffffff" />
            <rect x="-1.2" y="3" width="2.4" height="2.4" fill="#ffffff" />
          </g>
        </g>
      )}

      {!walking && !isError && (isMeeting || working) && (
        <g transform="translate(18, -32)">
          <rect
            x="-11"
            y="-8"
            width="22"
            height="14"
            fill={isMeeting ? "#4f46e5" : "#0f172a"}
            stroke={isMeeting ? "#a5b4fc" : theme.accent}
            strokeWidth="2"
          />
          <rect x="-7" y="6" width="4" height="3" fill={isMeeting ? "#4f46e5" : "#0f172a"} />
          <rect x="-7" y="-2" width="3" height="3" fill={isMeeting ? "#ffffff" : theme.accent} className="anim-dot-1" />
          <rect x="-1.5" y="-2" width="3" height="3" fill={isMeeting ? "#ffffff" : theme.accent} className="anim-dot-2" />
          <rect x="4" y="-2" width="3" height="3" fill={isMeeting ? "#ffffff" : theme.accent} className="anim-dot-3" />
        </g>
      )}
    </g>
  );
});

/** Resident 16-bit Security Officer NPC in Seguridad · SOC */
function PixelSecurityNpc() {
  return (
    <g transform={`translate(${SECURITY_NPC_POS.x}, ${SECURITY_NPC_POS.y})`}>
      <rect x="-15" y="19" width="30" height="4" fill="rgba(2,6,23,0.65)" />
      <g className="anim-typing">
        <rect x="-8" y="14" width="6" height="6" fill="#0f172a" />
        <rect x="2" y="14" width="6" height="6" fill="#0f172a" />
        <rect x="-9" y="18" width="7" height="3" fill="#020617" />
        <rect x="2" y="18" width="7" height="3" fill="#020617" />

        {/* Tactical slate/crimson jacket + amber shield badge */}
        <rect x="-11" y="-1" width="22" height="17" fill="#020617" />
        <rect x="-12" y="1" width="24" height="14" fill="#020617" />
        <rect x="-10" y="1" width="20" height="14" fill="#334155" />
        <rect x="-10" y="11" width="20" height="4" fill="#1e293b" />
        <rect x="-4" y="1" width="8" height="12" fill="#991b1b" />
        {/* Tiny gold shield emblem on chest */}
        <rect x="2.5" y="3.5" width="5" height="5.5" fill="#f59e0b" stroke="#0f172a" strokeWidth="1" />
        <rect x="4" y="5" width="2" height="2.5" fill="#fef3c7" />

        <g className="anim-hand-l">
          <rect x="-15" y="2" width="5" height="8.5" fill="#020617" />
          <rect x="-14" y="3" width="3.5" height="5" fill="#334155" />
          <rect x="-14" y="8" width="3.5" height="2" fill="#fcd3a8" />
        </g>
        <g className="anim-hand-r">
          <rect x="10" y="2" width="5" height="8.5" fill="#020617" />
          <rect x="10.5" y="3" width="3.5" height="5" fill="#334155" />
          <rect x="10.5" y="8" width="3.5" height="2" fill="#fcd3a8" />
        </g>

        <rect x="-11" y="-24" width="22" height="24" fill="#020617" />
        <rect x="-13" y="-22" width="26" height="20" fill="#020617" />
        <rect x="-10" y="-22" width="20" height="19" fill="#fcd3a8" />
        {/* Dark slicked hair + amber cyber-visor */}
        <rect x="-11" y="-24" width="22" height="7" fill="#0f172a" />
        <rect x="-8" y="-26" width="16" height="3" fill="#1e293b" />
        <rect x="-12" y="-21" width="2.5" height="8" fill="#0f172a" />
        <rect x="9.5" y="-21" width="2.5" height="8" fill="#0f172a" />
        {/* Red-amber SOC scanner visor */}
        <rect x="-9.5" y="-14.5" width="19" height="5" fill="#0f172a" />
        <rect x="-8.5" y="-13.6" width="17" height="3.2" fill="#f43f5e" opacity="0.88" />
        <rect x="-6.5" y="-13" width="6" height="1.2" fill="#fde047" opacity="0.85" />
        {/* Comms earpiece */}
        <rect x="10.5" y="-15" width="3" height="6" fill="#f59e0b" />
        <rect x="-2" y="-7" width="4" height="1.5" fill="#7c2d12" />
      </g>
      {/* Animated crimson/amber radar pulse bubble */}
      <g transform="translate(18, -31)">
        <rect x="-11" y="-8" width="22" height="14" fill="#450a0a" stroke="#f87171" strokeWidth="2" />
        <rect x="-7" y="6" width="4" height="3" fill="#450a0a" />
        <rect x="-7" y="-2" width="3" height="3" fill="#fca5a5" className="anim-dot-1" />
        <rect x="-1.5" y="-2" width="3" height="3" fill="#fbbf24" className="anim-dot-2" />
        <rect x="4" y="-2" width="3" height="3" fill="#34d399" className="anim-dot-3" />
      </g>
    </g>
  );
}

/** Resident 16-bit QA Specialist NPC in QA & Releases Lab */
function PixelQaNpc() {
  return (
    <g transform={`translate(${QA_NPC_POS.x}, ${QA_NPC_POS.y})`}>
      <rect x="-15" y="19" width="30" height="4" fill="rgba(2,6,23,0.65)" />
      <g className="anim-typing">
        <rect x="-8" y="14" width="6" height="6" fill="#1e293b" />
        <rect x="2" y="14" width="6" height="6" fill="#1e293b" />
        <rect x="-9" y="18" width="7" height="3" fill="#0f172a" />
        <rect x="2" y="18" width="7" height="3" fill="#0f172a" />

        {/* Crisp white/cyan QA lab coat over teal sweater */}
        <rect x="-11" y="-1" width="22" height="17" fill="#0f172a" />
        <rect x="-12" y="1" width="24" height="14" fill="#0f172a" />
        <rect x="-10" y="1" width="20" height="14" fill="#e2e8f0" />
        <rect x="-4" y="1" width="8" height="14" fill="#0891b2" />
        <rect x="-10" y="11" width="20" height="4" fill="#cbd5e1" />
        <rect x="-4" y="11" width="8" height="4" fill="#0e7490" />

        <g className="anim-hand-l">
          <rect x="-15" y="2" width="5" height="8.5" fill="#0f172a" />
          <rect x="-14" y="3" width="3.5" height="5" fill="#e2e8f0" />
          <rect x="-14" y="8" width="3.5" height="2" fill="#fde0b8" />
        </g>
        <g className="anim-hand-r">
          <rect x="10" y="2" width="5" height="8.5" fill="#0f172a" />
          <rect x="10.5" y="3" width="3.5" height="5" fill="#e2e8f0" />
          <rect x="10.5" y="8" width="3.5" height="2" fill="#fde0b8" />
        </g>

        <rect x="-11" y="-24" width="22" height="24" fill="#0f172a" />
        <rect x="-13" y="-22" width="26" height="20" fill="#0f172a" />
        <rect x="-10" y="-22" width="20" height="19" fill="#fde0b8" />
        {/* Neat dark-teal tinted bob hair */}
        <rect x="-11" y="-24" width="22" height="8" fill="#134e4a" />
        <rect x="-8" y="-26" width="16" height="3" fill="#0f766e" />
        <rect x="-12" y="-21" width="3" height="11" fill="#134e4a" />
        <rect x="9" y="-21" width="3" height="11" fill="#134e4a" />
        <rect x="-6" y="-23" width="5" height="2" fill="#2dd4bf" opacity="0.45" />
        {/* Round lab glasses + bright eyes */}
        <g className="anim-blink">
          <rect x="-6.5" y="-13" width="3.5" height="4" fill="#0f172a" />
          <rect x="3" y="-13" width="3.5" height="4" fill="#0f172a" />
          <rect x="-5.5" y="-12.5" width="1.2" height="1.2" fill="#ffffff" />
          <rect x="4" y="-12.5" width="1.2" height="1.2" fill="#ffffff" />
        </g>
        <rect x="-8.5" y="-14" width="6.5" height="5.5" fill="#22d3ee" opacity="0.16" stroke="#0f172a" strokeWidth="1.4" />
        <rect x="2" y="-14" width="6.5" height="5.5" fill="#22d3ee" opacity="0.16" stroke="#0f172a" strokeWidth="1.4" />
        <rect x="-2" y="-12" width="4" height="1.3" fill="#0f172a" />
        <rect x="-9.5" y="-8.5" width="3" height="2" fill="#fda4af" opacity="0.72" />
        <rect x="6.5" y="-8.5" width="3" height="2" fill="#fda4af" opacity="0.72" />
        <rect x="-2" y="-6.5" width="4" height="1.5" fill="#7c2d12" />
      </g>
      {/* Green/cyan QA check bubble */}
      <g transform="translate(18, -31)">
        <rect x="-11" y="-8" width="22" height="14" fill="#083344" stroke="#22d3ee" strokeWidth="2" />
        <rect x="-7" y="6" width="4" height="3" fill="#083344" />
        <rect x="-7" y="-2" width="3" height="3" fill="#34d399" className="anim-dot-1" />
        <rect x="-1.5" y="-2" width="3" height="3" fill="#22d3ee" className="anim-dot-2" />
        <rect x="4" y="-2" width="3" height="3" fill="#a7f3d0" className="anim-dot-3" />
      </g>
    </g>
  );
}

/** Upgraded 16-bit Accountant NPC with banker's visor, waistcoat, tie & ledger bubble */
function PixelAccountantNpc() {
  return (
    <g transform={`translate(${ACCOUNTANT_NPC_POS.x}, ${ACCOUNTANT_NPC_POS.y})`}>
      <rect x="-15" y="19" width="30" height="4" fill="rgba(2,6,23,0.65)" />
      <g className="anim-typing">
        <rect x="-8" y="14" width="6" height="6" fill="#1e293b" />
        <rect x="2" y="14" width="6" height="6" fill="#1e293b" />
        <rect x="-9" y="18" width="7" height="3" fill="#0f172a" />
        <rect x="2" y="18" width="7" height="3" fill="#0f172a" />

        <rect x="-11" y="-1" width="22" height="17" fill="#0f172a" />
        <rect x="-12" y="1" width="24" height="14" fill="#0f172a" />
        <rect x="-10" y="1" width="20" height="14" fill="#059669" />
        <rect x="-10" y="11" width="20" height="4" fill="#047857" />
        <rect x="-4.5" y="1" width="9" height="12" fill="#f8fafc" />
        <rect x="-1.2" y="2.5" width="2.4" height="9" fill="#fbbf24" />
        <rect x="-1.8" y="2" width="3.6" height="2" fill="#d97706" />

        <g className="anim-hand-l">
          <rect x="-15" y="2" width="5" height="8.5" fill="#0f172a" />
          <rect x="-14" y="3" width="3.5" height="5" fill="#f8fafc" />
          <rect x="-14" y="8" width="3.5" height="2" fill="#fde0b8" />
        </g>
        <g className="anim-hand-r">
          <rect x="10" y="2" width="5" height="8.5" fill="#0f172a" />
          <rect x="10.5" y="3" width="3.5" height="5" fill="#f8fafc" />
          <rect x="10.5" y="8" width="3.5" height="2" fill="#fde0b8" />
        </g>

        <rect x="-11" y="-24" width="22" height="24" fill="#0f172a" />
        <rect x="-13" y="-22" width="26" height="20" fill="#0f172a" />
        <rect x="-10" y="-22" width="20" height="19" fill="#fde0b8" />
        <rect x="-11" y="-24" width="22" height="7" fill="#475569" />
        <rect x="-8" y="-25.5" width="16" height="2.5" fill="#64748b" />
        <rect x="-12" y="-20" width="2.5" height="7" fill="#475569" />
        <rect x="9.5" y="-20" width="2.5" height="7" fill="#475569" />
        <rect x="-14" y="-18.5" width="28" height="5" fill="#10b981" stroke="#064e3b" strokeWidth="1.5" />
        <rect x="-11" y="-17.5" width="9" height="1.5" fill="#a7f3d0" opacity="0.7" />
        <g className="anim-blink">
          <rect x="-6.5" y="-12.5" width="3.5" height="4" fill="#0f172a" />
          <rect x="3" y="-12.5" width="3.5" height="4" fill="#0f172a" />
          <rect x="-5.5" y="-12" width="1.2" height="1.2" fill="#ffffff" />
          <rect x="4" y="-12" width="1.2" height="1.2" fill="#ffffff" />
        </g>
        <rect x="-8" y="-13.5" width="6" height="5" fill="none" stroke="#1e293b" strokeWidth="1.2" />
        <rect x="2" y="-13.5" width="6" height="5" fill="none" stroke="#1e293b" strokeWidth="1.2" />
        <rect x="-2" y="-11.5" width="4" height="1.2" fill="#1e293b" />
        <rect x="-9.5" y="-8" width="3" height="2" fill="#fda4af" opacity="0.7" />
        <rect x="6.5" y="-8" width="3" height="2" fill="#fda4af" opacity="0.7" />
        <rect x="-2" y="-6" width="4" height="1.5" fill="#7c2d12" />
      </g>
      <g transform="translate(18, -31)">
        <rect x="-11" y="-8" width="22" height="14" fill="#064e3b" stroke="#34d399" strokeWidth="2" />
        <rect x="-7" y="6" width="4" height="3" fill="#064e3b" />
        <rect x="-7" y="-2" width="3" height="3" fill="#fde047" className="anim-dot-1" />
        <rect x="-1.5" y="-2" width="3" height="3" fill="#fde047" className="anim-dot-2" />
        <rect x="4" y="-2" width="3" height="3" fill="#fde047" className="anim-dot-3" />
      </g>
    </g>
  );
}

/** Upgraded 16-bit HR Recruiter NPC with layered auburn hair, tailored violet blazer & HR badge */
function PixelRecruiterNpc() {
  return (
    <g transform={`translate(${RECRUITER_NPC_POS.x}, ${RECRUITER_NPC_POS.y})`}>
      <rect x="-15" y="19" width="30" height="4" fill="rgba(2,6,23,0.65)" />
      <g className="anim-typing">
        <rect x="-8" y="14" width="6" height="6" fill="#1e293b" />
        <rect x="2" y="14" width="6" height="6" fill="#1e293b" />
        <rect x="-9" y="18" width="7" height="3" fill="#0f172a" />
        <rect x="2" y="18" width="7" height="3" fill="#0f172a" />

        <rect x="-11" y="-1" width="22" height="17" fill="#0f172a" />
        <rect x="-12" y="1" width="24" height="14" fill="#0f172a" />
        <rect x="-10" y="1" width="20" height="14" fill="#7c3aed" />
        <rect x="-10" y="11" width="20" height="4" fill="#5b21b6" />
        <rect x="-4.5" y="1" width="9" height="12" fill="#f8fafc" />
        <rect x="-1" y="1" width="2" height="4" fill="#06b6d4" />
        <rect x="-2.5" y="5" width="5" height="5.5" fill="#22d3ee" stroke="#0f172a" strokeWidth="1" />
        <rect x="-1.5" y="6" width="3" height="1.5" fill="#f8fafc" />

        <g className="anim-hand-l">
          <rect x="-15" y="2" width="5" height="8.5" fill="#0f172a" />
          <rect x="-14" y="3" width="3.5" height="5" fill="#7c3aed" />
          <rect x="-14" y="8" width="3.5" height="2" fill="#fed7aa" />
        </g>
        <g className="anim-hand-r">
          <rect x="10" y="2" width="5" height="8.5" fill="#0f172a" />
          <rect x="10.5" y="3" width="3.5" height="5" fill="#7c3aed" />
          <rect x="10.5" y="8" width="3.5" height="2" fill="#fed7aa" />
        </g>

        <rect x="-11" y="-24" width="22" height="24" fill="#0f172a" />
        <rect x="-13" y="-22" width="26" height="20" fill="#0f172a" />
        <rect x="-10" y="-22" width="20" height="19" fill="#fed7aa" />
        <rect x="-11" y="-24" width="22" height="8" fill="#9a3412" />
        <rect x="-8" y="-26" width="16" height="3" fill="#c2410c" />
        <rect x="-12" y="-21" width="3.5" height="13" fill="#9a3412" />
        <rect x="8.5" y="-21" width="3.5" height="13" fill="#9a3412" />
        <rect x="-6" y="-23" width="5" height="2" fill="#fb923c" opacity="0.55" />
        <rect x="5" y="-19" width="4" height="2" fill="#f472b6" />

        <g className="anim-blink">
          <rect x="-6.5" y="-13.5" width="3.5" height="4.5" fill="#0f172a" />
          <rect x="3" y="-13.5" width="3.5" height="4.5" fill="#0f172a" />
          <rect x="-5.5" y="-13" width="1.5" height="1.5" fill="#ffffff" />
          <rect x="4" y="-13" width="1.5" height="1.5" fill="#ffffff" />
        </g>
        <rect x="-9.5" y="-8.5" width="3" height="2" fill="#fda4af" opacity="0.8" />
        <rect x="6.5" y="-8.5" width="3" height="2" fill="#fda4af" opacity="0.8" />
        <rect x="-2.5" y="-7" width="5" height="1.5" fill="#7c2d12" />
        <rect x="-3" y="-8" width="1.2" height="1.2" fill="#7c2d12" />
        <rect x="1.8" y="-8" width="1.2" height="1.2" fill="#7c2d12" />
      </g>
      <g transform="translate(18, -31)">
        <rect x="-11" y="-8" width="22" height="14" fill="#3b0764" stroke="#c084fc" strokeWidth="2" />
        <rect x="-7" y="6" width="4" height="3" fill="#3b0764" />
        <rect x="-7" y="-2" width="3" height="3" fill="#e9d5ff" className="anim-dot-1" />
        <rect x="-1.5" y="-2" width="3" height="3" fill="#38bdf8" className="anim-dot-2" />
        <rect x="4" y="-2" width="3" height="3" fill="#34d399" className="anim-dot-3" />
      </g>
    </g>
  );
}

type CatBehavior = "sleeping" | "walking" | "eating" | "grooming" | "playing" | "lounging";

interface CatWaypoint {
  x: number;
  y: number;
  activity: Exclude<CatBehavior, "walking">;
  durationMs: number;
}

const CAT_ROUTINE: CatWaypoint[] = [
  { x: 1452, y: 642, activity: "sleeping", durationMs: 5600 },
  { x: 1438, y: 556, activity: "eating", durationMs: 4600 },
  { x: 1334, y: 514, activity: "grooming", durationMs: 4200 },
  { x: 1404, y: 634, activity: "playing", durationMs: 4600 },
  { x: 1298, y: 424, activity: "lounging", durationMs: 3800 },
];

/** Living, roaming, interactive 16-bit ginger tabby Office Cat inside Zona Café! */
export const OfficeCat = memo(function OfficeCat() {
  const { t } = useI18n();
  const [catState, setCatState] = useState<{
    x: number;
    y: number;
    facing: "left" | "right";
    behavior: CatBehavior;
    stepPhase: number;
  }>({
    x: CAT_ROUTINE[0].x,
    y: CAT_ROUTINE[0].y,
    facing: "left",
    behavior: "sleeping",
    stepPhase: 0,
  });
  const [pettedUntil, setPettedUntil] = useState<number>(0);

  const simRef = useRef({
    x: CAT_ROUTINE[0].x,
    y: CAT_ROUTINE[0].y,
    facing: "left" as "left" | "right",
    behavior: "sleeping" as CatBehavior,
    routineIdx: 0,
    phaseElapsedMs: 0,
    stepPhase: 0,
  });

  useEffect(() => {
    if (
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
    ) {
      return;
    }

    let rafId = 0;
    let lastTs = performance.now();
    let lastRenderTs = 0;

    const tick = (now: number) => {
      if (document.visibilityState !== "visible") {
        rafId = 0;
        return;
      }
      const dtMs = Math.min(80, now - lastTs);
      lastTs = now;
      const s = simRef.current;

      if (s.behavior !== "walking") {
        s.phaseElapsedMs += dtMs;
        const currentStop = CAT_ROUTINE[s.routineIdx];
        if (s.phaseElapsedMs >= currentStop.durationMs) {
          s.routineIdx = (s.routineIdx + 1) % CAT_ROUTINE.length;
          s.behavior = "walking";
          s.phaseElapsedMs = 0;
          lastRenderTs = now;
          setCatState({
            x: s.x,
            y: s.y,
            facing: s.facing,
            behavior: s.behavior,
            stepPhase: s.stepPhase,
          });
        }
      } else {
        const dest = CAT_ROUTINE[s.routineIdx];
        const dx = dest.x - s.x;
        const dy = dest.y - s.y;
        const dist = Math.hypot(dx, dy);
        const speedPxPerSec = 54;
        const step = (speedPxPerSec * dtMs) / 1000;
        if (Math.abs(dx) > 1) {
          s.facing = dx < 0 ? "left" : "right";
        }
        s.stepPhase += (dtMs / 1000) * 8;
        let arrived = false;
        if (dist <= step) {
          s.x = dest.x;
          s.y = dest.y;
          s.behavior = dest.activity;
          s.phaseElapsedMs = 0;
          if (dest.activity === "eating") s.facing = "right";
          if (dest.activity === "playing") s.facing = "left";
          arrived = true;
        } else {
          s.x += (dx / dist) * step;
          s.y += (dy / dist) * step;
        }
        // Throttle pixel-art walking cadence to ~16 FPS (zero 60 Hz React churn!)
        if (arrived || now - lastRenderTs >= 60) {
          lastRenderTs = now;
          setCatState({
            x: s.x,
            y: s.y,
            facing: s.facing,
            behavior: s.behavior,
            stepPhase: s.stepPhase,
          });
        }
      }

      rafId = requestAnimationFrame(tick);
    };

    const start = () => {
      if (rafId || document.visibilityState !== "visible") return;
      lastTs = performance.now();
      rafId = requestAnimationFrame(tick);
    };

    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        start();
      } else if (rafId) {
        cancelAnimationFrame(rafId);
        rafId = 0;
      }
    };

    document.addEventListener("visibilitychange", onVisibility);
    start();
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, []);

  useEffect(() => {
    if (!pettedUntil) return;
    const rem = pettedUntil - Date.now();
    if (rem <= 0) {
      setPettedUntil(0);
      return;
    }
    const t = window.setTimeout(() => setPettedUntil(0), rem + 20);
    return () => window.clearTimeout(t);
  }, [pettedUntil]);

  const isPetted = pettedUntil > Date.now();
  const flip = catState.facing === "left" ? "scale(-1, 1)" : "scale(1, 1)";
  const pawFrame = Math.floor(catState.stepPhase) % 2;
  const isSleeping = catState.behavior === "sleeping" && !isPetted;
  const isEating = catState.behavior === "eating";
  const isPlaying = catState.behavior === "playing";
  const isGrooming = catState.behavior === "grooming";
  const isWalking = catState.behavior === "walking";

  return (
    <g
      transform={`translate(${catState.x}, ${catState.y})`}
      className="cursor-pointer pixel-art focus:outline-none"
      role="button"
      tabIndex={0}
      aria-label={t("office.catAriaLabel")}
      onClick={(e) => {
        e.stopPropagation();
        setPettedUntil(Date.now() + 2400);
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          e.stopPropagation();
          setPettedUntil(Date.now() + 2400);
        }
      }}
    >
      <title>{t("office.catTitle")}</title>

      <rect x="-15" y="7" width="30" height="4" fill="rgba(2,6,23,0.48)" />

      {isSleeping ? (
        <g>
          <g className="anim-cat">
            <rect x="-14" y="-9" width="27" height="16" fill="#431407" />
            <rect x="-12" y="-11" width="23" height="20" fill="#431407" />
            <rect x="-12" y="-7" width="23" height="13" fill="#fb923c" />
            <rect x="-10" y="-9" width="19" height="14" fill="#fb923c" />
            <rect x="-9" y="-9" width="3" height="5" fill="#c2410c" />
            <rect x="-3" y="-9" width="3" height="6" fill="#c2410c" />
            <rect x="2" y="-11" width="11" height="10" fill="#fb923c" stroke="#431407" strokeWidth="1.5" />
            <rect x="3" y="-14" width="3.5" height="3.5" fill="#f97316" />
            <rect x="4" y="-13" width="1.5" height="2" fill="#fda4af" />
            <rect x="9" y="-14" width="3.5" height="3.5" fill="#f97316" />
            <rect x="10" y="-13" width="1.5" height="2" fill="#fda4af" />
            <rect x="5" y="-5" width="7" height="4" fill="#fff7ed" />
            <rect x="4.5" y="-7.5" width="3" height="1.2" fill="#431407" />
            <rect x="9" y="-7.5" width="3" height="1.2" fill="#431407" />
            <rect x="8" y="-4.5" width="2" height="1.5" fill="#fb7185" />
            <rect x="-8" y="3" width="6" height="3" fill="#fff7ed" />
            <rect x="-15" y="-1" width="6" height="4" fill="#f97316" stroke="#431407" strokeWidth="1.5" />
            <rect x="-14" y="0" width="2" height="2" fill="#c2410c" />
          </g>
          <g transform="translate(10, -16)">
            <text x="0" y="0" fill="#bae6fd" fontSize="8" fontFamily="monospace" fontWeight="bold" className="anim-zzz-1">
              z
            </text>
            <text x="5" y="-4" fill="#e0f2fe" fontSize="9.5" fontFamily="monospace" fontWeight="bold" className="anim-zzz-2">
              Z
            </text>
            <text x="10" y="-9" fill="#7dd3fc" fontSize="7.5" fontFamily="monospace" fontWeight="bold" className="anim-zzz-3">
              z
            </text>
          </g>
        </g>
      ) : (
        <g transform={flip}>
          <g className={isPlaying ? "anim-typing" : ""}>
            <g transform="translate(-12, -3)">
              <g className="anim-tail">
                <rect x="-8" y="-9" width="4" height="11" fill="#f97316" stroke="#431407" strokeWidth="1.5" />
                <rect x="-8" y="-6" width="4" height="2" fill="#c2410c" />
                <rect x="-8" y="-10" width="4" height="2.5" fill="#fff7ed" />
              </g>
            </g>

            <rect x="-10" y={isWalking ? (pawFrame === 0 ? 3 : 1) : 3} width="4" height="6" fill="#f97316" stroke="#431407" strokeWidth="1.2" />
            <rect x="-10" y={isWalking ? (pawFrame === 0 ? 7 : 5) : 7} width="4" height="2" fill="#fff7ed" />
            <rect x="-4" y={isWalking ? (pawFrame === 0 ? 1 : 3) : 3} width="4" height="6" fill="#ea580c" stroke="#431407" strokeWidth="1.2" />
            <rect x="-4" y={isWalking ? (pawFrame === 0 ? 5 : 7) : 7} width="4" height="2" fill="#fff7ed" />
            <rect x="4" y={isWalking ? (pawFrame === 0 ? 1 : 3) : 3} width="4" height="6" fill="#f97316" stroke="#431407" strokeWidth="1.2" />
            <rect x="4" y={isWalking ? (pawFrame === 0 ? 5 : 7) : 7} width="4" height="2" fill="#fff7ed" />
            <rect
              x="9"
              y={isGrooming || isPlaying ? -2 : isWalking ? (pawFrame === 0 ? 3 : 1) : 3}
              width="4"
              height="6"
              fill="#fb923c"
              stroke="#431407"
              strokeWidth="1.2"
            />
            <rect
              x="9"
              y={isGrooming || isPlaying ? 2 : isWalking ? (pawFrame === 0 ? 7 : 5) : 7}
              width="4"
              height="2"
              fill="#fff7ed"
            />

            <rect x="-12" y="-7" width="23" height="12" fill="#431407" />
            <rect x="-11" y="-6" width="21" height="10" fill="#fb923c" />
            <rect x="-9" y="1" width="16" height="3" fill="#fff7ed" />
            <rect x="-8" y="-6" width="3" height="5" fill="#c2410c" />
            <rect x="-2" y="-6" width="3" height="5" fill="#c2410c" />
            <rect x="4" y="-6" width="2.5" height="4" fill="#c2410c" />

            <rect x="6" y="-5" width="4" height="7" fill="#ef4444" />
            <rect x="8.5" y="0" width="2.5" height="2.5" fill="#fbbf24" />

            <g transform={isEating ? "translate(4, 5)" : "translate(0, 0)"}>
              <g className={isEating ? "anim-typing" : ""}>
                <rect x="4" y="-17" width="14" height="12" fill="#431407" />
                <rect x="5" y="-16" width="12" height="10" fill="#fb923c" />
                <rect x="9" y="-16" width="1.5" height="3" fill="#c2410c" />
                <rect x="12" y="-16" width="1.5" height="3" fill="#c2410c" />
                <rect x="5" y="-20" width="4" height="4" fill="#431407" />
                <rect x="6" y="-19" width="2.5" height="3" fill="#f97316" />
                <rect x="6.5" y="-18.5" width="1.5" height="2" fill="#fda4af" />
                <rect x="13" y="-20" width="4" height="4" fill="#431407" />
                <rect x="13.5" y="-19" width="2.5" height="3" fill="#f97316" />
                <rect x="14" y="-18.5" width="1.5" height="2" fill="#fda4af" />
                <rect x="8" y="-10" width="9" height="4" fill="#fff7ed" />
                <rect x="12" y="-9.5" width="2.2" height="1.8" fill="#fb7185" />
                {isEating || isPetted ? (
                  <>
                    <rect x="7.5" y="-12.5" width="3" height="1.3" fill="#431407" />
                    <rect x="13" y="-12.5" width="3" height="1.3" fill="#431407" />
                  </>
                ) : (
                  <g className="anim-blink">
                    <rect x="7.5" y="-13.5" width="2.8" height="3.2" fill="#10b981" />
                    <rect x="8.3" y="-13.2" width="1.4" height="2.6" fill="#0f172a" />
                    <rect x="8" y="-13.2" width="1" height="1" fill="#ffffff" />
                    <rect x="13" y="-13.5" width="2.8" height="3.2" fill="#10b981" />
                    <rect x="13.8" y="-13.2" width="1.4" height="2.6" fill="#0f172a" />
                    <rect x="13.5" y="-13.2" width="1" height="1" fill="#ffffff" />
                  </g>
                )}
              </g>
            </g>
          </g>
        </g>
      )}

      {(isPetted || isEating || isGrooming) && (
        <g transform="translate(2, -24)">
          <g className="anim-heart">
            <rect x="-4" y="-2" width="3" height="3" fill="#fb7185" />
            <rect x="1" y="-2" width="3" height="3" fill="#fb7185" />
            <rect x="-4" y="0" width="8" height="3" fill="#f43f5e" />
            <rect x="-2" y="3" width="4" height="2" fill="#f43f5e" />
            <rect x="-1" y="5" width="2" height="1.5" fill="#e11d48" />
          </g>
        </g>
      )}

      {isPetted && (
        <g transform="translate(0, -34)">
          <rect x="-24" y="-10" width="48" height="15" rx="2" fill="#0f172a" stroke="#fb7185" strokeWidth="1.8" />
          <text
            x="0"
            y="1"
            textAnchor="middle"
            fill="#fecdd3"
            fontSize="8.5"
            fontFamily="monospace"
            fontWeight="bold"
          >
            {t("office.catMeow")}
          </text>
        </g>
      )}
    </g>
  );
});

const SKY_THEMES: Record<
  DayPhase,
  {
    skyTop: string;
    skyMid: string;
    skyLow: string;
    buildingDark: string;
    buildingMid: string;
    windowLit: boolean;
    windowShaftGrad: string;
    windowShaftOuterOpacity: number;
    windowShaftInnerOpacity: number;
    ambientTint: string;
    ambientOpacity: number;
    lampsOn: boolean;
  }
> = {
  dawn: {
    skyTop: "#6366f1",
    skyMid: "#fb7185",
    skyLow: "#fde68a",
    buildingDark: "#312e81",
    buildingMid: "#4338ca",
    windowLit: true,
    windowShaftGrad: "url(#windowShaftDawn)",
    windowShaftOuterOpacity: 0.22,
    windowShaftInnerOpacity: 0.12,
    ambientTint: "#fbbf24",
    ambientOpacity: 0.04,
    lampsOn: false,
  },
  day: {
    skyTop: "#0284c7",
    skyMid: "#38bdf8",
    skyLow: "#bae6fd",
    buildingDark: "#334155",
    buildingMid: "#475569",
    windowLit: false,
    windowShaftGrad: "url(#windowShaftDay)",
    windowShaftOuterOpacity: 0.24,
    windowShaftInnerOpacity: 0.14,
    ambientTint: "#fef3c7",
    ambientOpacity: 0.04,
    lampsOn: false,
  },
  dusk: {
    skyTop: "#312e81",
    skyMid: "#c2410c",
    skyLow: "#fbbf24",
    buildingDark: "#1e1b4b",
    buildingMid: "#3b1d4a",
    windowLit: true,
    windowShaftGrad: "url(#windowShaftDusk)",
    windowShaftOuterOpacity: 0.21,
    windowShaftInnerOpacity: 0.12,
    ambientTint: "#7c2d12",
    ambientOpacity: 0.08,
    lampsOn: true,
  },
  night: {
    skyTop: "#0b1335",
    skyMid: "#0f1d4a",
    skyLow: "#1e293b",
    buildingDark: "#1e293b",
    buildingMid: "#172554",
    windowLit: true,
    windowShaftGrad: "url(#windowShaftNight)",
    windowShaftOuterOpacity: 0.15,
    windowShaftInnerOpacity: 0.08,
    ambientTint: "#08122e",
    ambientOpacity: 0.14,
    lampsOn: true,
  },
};

const ROOM_PLAQUE_STYLES: Array<{
  id: RoomPlaqueId;
  stroke: string;
  strokeOpacity?: number;
  fill: string;
}> = [
  { id: "director", stroke: "#52525b", fill: "#fde68a" },
  { id: "meetings", stroke: "#14b8a6", strokeOpacity: 0.65, fill: "#99f6e4" },
  { id: "security", stroke: "#f43f5e", strokeOpacity: 0.72, fill: "#fecdd3" },
  { id: "accounting", stroke: "#10b981", strokeOpacity: 0.72, fill: "#a7f3d0" },
  { id: "dev", stroke: "#52525b", fill: "#f5f5f5" },
  { id: "qa", stroke: "#06b6d4", strokeOpacity: 0.72, fill: "#a5f3fc" },
  { id: "hr", stroke: "#a78bfa", strokeOpacity: 0.72, fill: "#ddd6fe" },
  { id: "cafe", stroke: "#52525b", fill: "#fed7aa" },
];

/** Richly detailed 8-room asymmetric 16-bit Pixel Art Studio Floorplan with completely clear doorways */
export const PixelOfficeBackdrop = memo(function PixelOfficeBackdrop({
  meetingActive,
  securityActive,
  qaActive,
  infraActive = false,
  dayPhase = "day",
  clockHours = 12,
  clockMinutes = 15,
  occupiedDeskIndices,
}: {
  meetingActive: boolean;
  securityActive: boolean;
  qaActive: boolean;
  infraActive?: boolean;
  dayPhase?: DayPhase;
  clockHours?: number;
  clockMinutes?: number;
  occupiedDeskIndices: Set<number>;
}) {
  const { lang } = useI18n();
  const roomPlaques = OFFICE_ROOM_PLAQUES[lang];
  const sky = SKY_THEMES[dayPhase];
  const isNight = dayPhase === "night";
  const isDusk = dayPhase === "dusk";
  const minAngleRad = ((clockMinutes * 6 - 90) * Math.PI) / 180;
  const hourAngleRad = ((((clockHours % 12) * 30 + clockMinutes * 0.5) - 90) * Math.PI) / 180;
  const minX = Math.round(Math.cos(minAngleRad) * 8);
  const minY = Math.round(Math.sin(minAngleRad) * 8);
  const hourX = Math.round(Math.cos(hourAngleRad) * 5.5);
  const hourY = Math.round(Math.sin(hourAngleRad) * 5.5);
  return (
    <g className="pixel-art">
      <defs>
        <pattern id="woodPlanks" width="32" height="16" patternUnits="userSpaceOnUse">
          <rect width="32" height="16" fill="#2b211b" />
          <rect x="0" y="0" width="31" height="7" fill="#3b2d24" />
          <rect x="0" y="0" width="31" height="1" fill="#4a382d" opacity="0.5" />
          <rect x="0" y="8" width="15" height="7" fill="#34271f" />
          <rect x="16" y="8" width="15" height="7" fill="#413127" />
        </pattern>
        <pattern id="meetingTiles" width="24" height="24" patternUnits="userSpaceOnUse">
          <rect width="24" height="24" fill="#1b2538" />
          <rect x="0" y="0" width="23" height="23" fill="#24324a" />
          <rect x="2" y="2" width="19" height="19" fill="#1e2a3f" />
        </pattern>
        <pattern id="securityTiles" width="24" height="24" patternUnits="userSpaceOnUse">
          <rect width="24" height="24" fill="#1b1218" />
          <rect x="0" y="0" width="23" height="23" fill="#271922" />
          <rect x="2" y="2" width="19" height="19" fill="#20141c" />
        </pattern>
        <pattern id="accountingTiles" width="24" height="24" patternUnits="userSpaceOnUse">
          <rect width="24" height="24" fill="#11201e" />
          <rect x="0" y="0" width="23" height="23" fill="#182e2a" />
          <rect x="2" y="2" width="19" height="19" fill="#142623" />
        </pattern>
        <pattern id="qaTiles" width="24" height="24" patternUnits="userSpaceOnUse">
          <rect width="24" height="24" fill="#0f1e29" />
          <rect x="0" y="0" width="23" height="23" fill="#162a39" />
          <rect x="2" y="2" width="19" height="19" fill="#122330" />
        </pattern>
        <pattern id="hrTiles" width="24" height="24" patternUnits="userSpaceOnUse">
          <rect width="24" height="24" fill="#1b152e" />
          <rect x="0" y="0" width="23" height="23" fill="#261e40" />
          <rect x="2" y="2" width="19" height="19" fill="#1f1835" />
        </pattern>
        <pattern id="cafeTiles" width="24" height="24" patternUnits="userSpaceOnUse">
          <rect width="12" height="12" fill="#352822" />
          <rect x="12" y="12" width="12" height="12" fill="#352822" />
          <rect x="12" y="0" width="12" height="12" fill="#46352c" />
          <rect x="0" y="12" width="12" height="12" fill="#46352c" />
        </pattern>
        <pattern id="hallTiles" width="20" height="20" patternUnits="userSpaceOnUse">
          <rect width="20" height="20" fill="#161e2e" />
          <rect x="1" y="1" width="18" height="18" fill="#1f293e" />
        </pattern>

        {/* HD-2D organic lighting gradients (inverse-square falloff to stopOpacity=0, zero hard edges) */}
        <radialGradient id="lightWarmCore" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#fffbeb" stopOpacity="0.95" />
          <stop offset="25%" stopColor="#fde68a" stopOpacity="0.68" />
          <stop offset="55%" stopColor="#f59e0b" stopOpacity="0.26" />
          <stop offset="80%" stopColor="#d97706" stopOpacity="0.07" />
          <stop offset="100%" stopColor="#d97706" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="lightWarmPool" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#fde68a" stopOpacity="0.72" />
          <stop offset="30%" stopColor="#fbbf24" stopOpacity="0.44" />
          <stop offset="60%" stopColor="#d97706" stopOpacity="0.16" />
          <stop offset="84%" stopColor="#b45309" stopOpacity="0.04" />
          <stop offset="100%" stopColor="#b45309" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="lightLampCone" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#fffbeb" stopOpacity="0.78" />
          <stop offset="24%" stopColor="#fde68a" stopOpacity="0.48" />
          <stop offset="56%" stopColor="#fbbf24" stopOpacity="0.20" />
          <stop offset="82%" stopColor="#d97706" stopOpacity="0.05" />
          <stop offset="100%" stopColor="#d97706" stopOpacity="0" />
        </linearGradient>
        <radialGradient id="lightBankerGreen" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#d1fae5" stopOpacity="0.88" />
          <stop offset="26%" stopColor="#34d399" stopOpacity="0.54" />
          <stop offset="56%" stopColor="#10b981" stopOpacity="0.20" />
          <stop offset="82%" stopColor="#059669" stopOpacity="0.05" />
          <stop offset="100%" stopColor="#059669" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="lightCafeBistro" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#fef3c7" stopOpacity="0.78" />
          <stop offset="28%" stopColor="#fb923c" stopOpacity="0.48" />
          <stop offset="58%" stopColor="#f59e0b" stopOpacity="0.18" />
          <stop offset="82%" stopColor="#c2410c" stopOpacity="0.04" />
          <stop offset="100%" stopColor="#c2410c" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="lightMonitorCyan" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#bae6fd" stopOpacity="0.65" />
          <stop offset="32%" stopColor="#38bdf8" stopOpacity="0.34" />
          <stop offset="65%" stopColor="#0284c7" stopOpacity="0.10" />
          <stop offset="100%" stopColor="#0284c7" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="lightInfraCyan" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#cffafe" stopOpacity="0.72" />
          <stop offset="30%" stopColor="#22d3ee" stopOpacity="0.38" />
          <stop offset="64%" stopColor="#0891b2" stopOpacity="0.12" />
          <stop offset="100%" stopColor="#0891b2" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="lightSocCrimson" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#fecdd3" stopOpacity="0.62" />
          <stop offset="30%" stopColor="#f43f5e" stopOpacity="0.34" />
          <stop offset="64%" stopColor="#be123c" stopOpacity="0.10" />
          <stop offset="100%" stopColor="#be123c" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="lightQaCyan" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#cffafe" stopOpacity="0.64" />
          <stop offset="32%" stopColor="#22d3ee" stopOpacity="0.34" />
          <stop offset="65%" stopColor="#0891b2" stopOpacity="0.10" />
          <stop offset="100%" stopColor="#0891b2" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="lightMeetingIndigo" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#c7d2fe" stopOpacity="0.60" />
          <stop offset="35%" stopColor="#818cf8" stopOpacity="0.28" />
          <stop offset="70%" stopColor="#4f46e5" stopOpacity="0.08" />
          <stop offset="100%" stopColor="#4f46e5" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="lightHrViolet" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#ede9fe" stopOpacity="0.56" />
          <stop offset="36%" stopColor="#a855f7" stopOpacity="0.26" />
          <stop offset="70%" stopColor="#7c3aed" stopOpacity="0.07" />
          <stop offset="100%" stopColor="#7c3aed" stopOpacity="0" />
        </radialGradient>

        {/* Window light shaft gradients per day phase (smooth vertical falloff to 0) */}
        <linearGradient id="windowShaftDawn" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#fef3c7" stopOpacity="0.90" />
          <stop offset="28%" stopColor="#fde68a" stopOpacity="0.56" />
          <stop offset="60%" stopColor="#fda4af" stopOpacity="0.22" />
          <stop offset="85%" stopColor="#fb7185" stopOpacity="0.06" />
          <stop offset="100%" stopColor="#fb7185" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="windowShaftDay" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#fffbeb" stopOpacity="0.92" />
          <stop offset="26%" stopColor="#fef9c3" stopOpacity="0.62" />
          <stop offset="58%" stopColor="#fef08a" stopOpacity="0.24" />
          <stop offset="84%" stopColor="#fef9c3" stopOpacity="0.06" />
          <stop offset="100%" stopColor="#fef9c3" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="windowShaftDusk" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#fde68a" stopOpacity="0.92" />
          <stop offset="28%" stopColor="#fb923c" stopOpacity="0.56" />
          <stop offset="62%" stopColor="#ea580c" stopOpacity="0.22" />
          <stop offset="86%" stopColor="#c2410c" stopOpacity="0.05" />
          <stop offset="100%" stopColor="#c2410c" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="windowShaftNight" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#e0f2fe" stopOpacity="0.85" />
          <stop offset="30%" stopColor="#7dd3fc" stopOpacity="0.48" />
          <stop offset="62%" stopColor="#38bdf8" stopOpacity="0.18" />
          <stop offset="86%" stopColor="#1d4ed8" stopOpacity="0.04" />
          <stop offset="100%" stopColor="#1d4ed8" stopOpacity="0" />
        </linearGradient>

        <clipPath id="directorWinClip">
          <rect x="172" y="32" width="96" height="26" />
        </clipPath>
      </defs>

      {/* Outer studio border */}
      <rect x="0" y="0" width={OFFICE_W} height={OFFICE_H} fill="#0b1120" />
      <rect x="12" y="12" width={OFFICE_W - 24} height={OFFICE_H - 24} fill="url(#hallTiles)" stroke="#475569" strokeWidth="4" />

      {/* Central horizontal hallway carpet runner (y = 307..331) */}
      <rect x="42" y="307" width="1436" height="24" fill="#312e81" opacity="0.4" />
      <rect x="46" y="309" width="1428" height="2" fill="#6366f1" opacity="0.32" />
      <rect x="46" y="327" width="1428" height="2" fill="#6366f1" opacity="0.32" />

      {/* ============================================================
          ROOM 1 (Top-Left): DESPACHO DEL DIRECTOR (x: 22..414)
      ============================================================ */}
      <rect x="22" y="22" width="392" height="272" fill="url(#woodPlanks)" stroke="#475569" strokeWidth="3" />
      <rect x="24" y="24" width="388" height="44" fill="#1e293b" />
      <rect x="24" y="66" width="388" height="6" fill="#5c3a21" />
      <rect x="24" y="72" width="388" height="5" fill="rgba(2,6,23,0.45)" />
      {/* Doorway (center x = 218) — 100% clear */}
      <rect x="184" y="290" width="68" height="8" fill="url(#hallTiles)" />
      <rect x="180" y="288" width="5" height="10" fill="#7c4f2b" />
      <rect x="251" y="288" width="5" height="10" fill="#7c4f2b" />
      <rect x="186" y="292" width="64" height="3" fill="#64748b" opacity="0.45" />

      {/* Floating sunlight dust motes near Director window (light shaft itself is in office-light-layer) */}
      {(dayPhase === "day" || dayPhase === "dawn") && (
        <g>
          <rect x="188" y="96" width="2.5" height="2.5" fill="#fef9c3" className="anim-sun-mote" />
          <rect x="236" y="108" width="2" height="2" fill="#fef9c3" className="anim-sun-mote" />
        </g>
      )}

      {/* Elegant standing floor lamp + framed Kadvora Forge emblem on right side of Director office */}
      <g transform="translate(362, 114)">
        <rect x="0" y="0" width="32" height="36" fill="#0f0f12" stroke="#b45309" strokeWidth="2" />
        <rect x="6" y="7" width="5" height="22" fill="#f5f3ef" />
        <polygon points="13,18 24,7 28,7 18,18 28,29 24,29" fill="#d97706" />
      </g>
      <g transform="translate(378, 224)">
        <rect x="-9" y="24" width="18" height="4" fill="rgba(2,6,23,0.48)" />
        <rect x="-7" y="21" width="14" height="4" fill="#334155" stroke="#0f172a" strokeWidth="1.2" />
        <rect x="-5" y="19.5" width="10" height="2" fill="#b45309" />
        <rect x="-1.5" y="-10" width="3" height="30" fill="#94a3b8" />
        <rect x="-0.5" y="-10" width="1" height="30" fill="#cbd5e1" opacity="0.6" />
        <rect x="-3" y="-11" width="6" height="2.5" fill="#d97706" />
        <polygon
          points="-12,-10 12,-10 8,-25 -8,-25"
          fill={sky.lampsOn ? "#fcd34d" : "#cbd5e1"}
          stroke={sky.lampsOn ? "#92400e" : "#475569"}
          strokeWidth="1.5"
        />
        <rect x="-7" y="-24" width="14" height="2" fill={sky.lampsOn ? "#fffbeb" : "#e2e8f0"} opacity="0.8" />
        {sky.lampsOn ? (
          <>
            <polygon points="-9,-11 9,-11 6,-21 -6,-21" fill="#fde68a" opacity="0.9" />
            <rect x="-10" y="-11.5" width="20" height="2" fill="#fffbeb" />
            <rect x="-3" y="-10" width="6" height="3" fill="#fffbeb" />
            <rect x="-2" y="-7.5" width="4" height="1.5" fill="#fde047" />
          </>
        ) : (
          <rect x="-9" y="-12" width="18" height="2" fill="#94a3b8" />
        )}
      </g>

      {/* Director executive rug */}
      <rect x="120" y="132" width="212" height="122" fill="#1e3a5f" stroke="#38bdf8" strokeWidth="2" opacity="0.78" />
      <rect x="130" y="142" width="192" height="102" fill="none" stroke="#7dd3fc" strokeWidth="1" opacity="0.45" />
      <rect x="124" y="136" width="6" height="6" fill="#fbbf24" opacity="0.7" />
      <rect x="322" y="136" width="6" height="6" fill="#fbbf24" opacity="0.7" />
      <rect x="124" y="244" width="6" height="6" fill="#fbbf24" opacity="0.7" />
      <rect x="322" y="244" width="6" height="6" fill="#fbbf24" opacity="0.7" />

      {/* Dynamic Cityscape Window (Dawn / Day / Dusk / Night synchronized to local clock) */}
      <rect x="166" y="26" width="108" height="38" fill="#0f172a" stroke="#64748b" strokeWidth="3" />
      <g clipPath="url(#directorWinClip)">
        <rect x="172" y="32" width="96" height="10" fill={sky.skyTop} />
        <rect x="172" y="42" width="96" height="9" fill={sky.skyMid} />
        <rect x="172" y="51" width="96" height="7" fill={sky.skyLow} />
        {dayPhase === "day" && (
          <>
            <rect x="179" y="34" width="8" height="8" fill="#fef08a" />
            <rect x="181" y="36" width="4" height="4" fill="#ffffff" opacity="0.7" />
            <g className="anim-cloud">
              <rect x="200" y="36" width="16" height="4" fill="#ffffff" opacity="0.92" />
              <rect x="204" y="34" width="8" height="3" fill="#ffffff" opacity="0.92" />
            </g>
            <g className="anim-cloud-slow">
              <rect x="238" y="39" width="18" height="4" fill="#f8fafc" opacity="0.88" />
              <rect x="242" y="37" width="10" height="3" fill="#f8fafc" opacity="0.88" />
            </g>
          </>
        )}
        {dayPhase === "dawn" && (
          <>
            <rect x="212" y="46" width="12" height="8" fill="#fef08a" />
            <rect x="214" y="48" width="8" height="4" fill="#ffffff" opacity="0.65" />
            <g className="anim-cloud">
              <rect x="182" y="36" width="18" height="4" fill="#fecdd3" opacity="0.85" />
              <rect x="242" y="38" width="14" height="3" fill="#fde68a" opacity="0.8" />
            </g>
          </>
        )}
        {dayPhase === "dusk" && (
          <>
            <rect x="246" y="46" width="11" height="8" fill="#fb923c" />
            <rect x="248" y="48" width="7" height="4" fill="#fef08a" />
            <g className="anim-cloud">
              <rect x="180" y="36" width="18" height="4" fill="#fdba74" opacity="0.75" />
            </g>
            <rect x="204" y="34" width="2" height="2" fill="#fef08a" className="anim-star-a" />
          </>
        )}
        {dayPhase === "night" && (
          <>
            <rect x="179" y="35" width="7" height="7" fill="#fef08a" />
            <rect x="182" y="35" width="4" height="4" fill={sky.skyTop} />
            <rect x="206" y="36" width="2" height="2" fill="#e2e8f0" className="anim-star-a" />
            <rect x="238" y="35" width="2" height="2" fill="#fef08a" className="anim-star-b" />
            <rect x="258" y="38" width="2" height="2" fill="#e2e8f0" className="anim-star-a" />
            <rect x="226" y="39" width="1.5" height="1.5" fill="#bae6fd" className="anim-star-b" />
          </>
        )}
        {/* City skyline silhouettes */}
        <rect x="174" y="46" width="16" height="12" fill={sky.buildingDark} />
        <rect x="194" y="42" width="20" height="16" fill={sky.buildingMid} />
        <rect x="224" y="44" width="18" height="14" fill={sky.buildingDark} />
        <rect x="246" y="40" width="20" height="18" fill={sky.buildingMid} />
        {sky.windowLit ? (
          <>
            <rect x="178" y="49" width="3" height="3" fill="#fde047" />
            <rect x="198" y="45" width="3" height="3" fill="#fde047" />
            <rect x="229" y="47" width="3" height="3" fill="#fb923c" />
            <rect x="252" y="45" width="3" height="3" fill="#38bdf8" />
          </>
        ) : (
          <>
            <rect x="178" y="49" width="3" height="3" fill="#bae6fd" opacity="0.65" />
            <rect x="198" y="45" width="3" height="3" fill="#e0f2fe" opacity="0.65" />
            <rect x="229" y="47" width="3" height="3" fill="#bae6fd" opacity="0.65" />
            <rect x="252" y="45" width="3" height="3" fill="#e0f2fe" opacity="0.65" />
          </>
        )}
      </g>
      <rect x="218" y="26" width="4" height="38" fill="#64748b" />

      {/* Bookshelf (Lecciones — interactive hitbox handled in OfficeRoomHotspots) */}
      <g>
        <rect x="34" y="125" width="74" height="5" fill="rgba(2,6,23,0.45)" />
        <rect x="34" y="90" width="74" height="36" fill="#5c3a21" stroke="#2d1b0e" strokeWidth="2" />
        <rect x="36" y="92" width="70" height="14" fill="#3f2614" />
        <rect x="36" y="109" width="70" height="14" fill="#3f2614" />
        <rect x="40" y="95" width="9" height="11" fill="#ef4444" />
        <rect x="51" y="96" width="7" height="10" fill="#38bdf8" />
        <rect x="60" y="94" width="11" height="12" fill="#34d399" />
        <rect x="73" y="96" width="9" height="10" fill="#fbbf24" />
        <rect x="84" y="95" width="10" height="11" fill="#a78bfa" />
        <rect x="96" y="97" width="7" height="9" fill="#f43f5e" />
        <rect x="40" y="112" width="14" height="11" fill="#fb923c" />
        <rect x="56" y="113" width="10" height="10" fill="#f472b6" />
        <rect x="68" y="111" width="14" height="12" fill="#22d3ee" />
        <rect x="84" y="113" width="15" height="10" fill="#fde047" />
        <rect x="92" y="83" width="10" height="7" fill="#c2410c" />
        <rect x="94" y="76" width="6" height="7" fill="#22c55e" />
        <rect x="91" y="78" width="3" height="3" fill="#16a34a" />
      </g>

      {/* Kanban Whiteboard (interactive hitbox handled in OfficeRoomHotspots) */}
      <g>
        <rect x="286" y="26" width="114" height="38" fill="#f1f5f9" stroke="#475569" strokeWidth="3" />
        <rect x="294" y="33" width="15" height="11" fill="#fde047" />
        <rect x="314" y="33" width="15" height="11" fill="#7dd3fc" />
        <rect x="334" y="33" width="15" height="11" fill="#86efac" />
        <rect x="354" y="33" width="15" height="11" fill="#c4b5fd" />
        <rect x="294" y="50" width="80" height="4" fill="#475569" />
        <rect x="300" y="64" width="54" height="3" fill="#64748b" />
        <rect x="306" y="62" width="8" height="2" fill="#ef4444" />
        <rect x="318" y="62" width="8" height="2" fill="#2563eb" />
      </g>

      {/* Director executive desk + articulated brass desk lamp + triple monitors + steaming coffee */}
      <rect x="138" y="154" width="172" height="6" fill="rgba(2,6,23,0.5)" />
      <rect x="138" y="112" width="172" height="42" fill="#7c4f2b" stroke="#2d1b0e" strokeWidth="3" />
      <rect x="142" y="116" width="164" height="8" fill="#9a6539" />
      {/* Articulated executive desk lamp at (150, 129) */}
      <rect x="143" y="132" width="10" height="4" fill="#334155" stroke="#0f172a" strokeWidth="1.2" />
      <rect x="145" y="125" width="2.5" height="7.5" fill="#94a3b8" />
      <rect x="146" y="122" width="5" height="2.5" fill="#cbd5e1" />
      <polygon
        points="146,123 157,123 159,129 148,129"
        fill={sky.lampsOn ? "#fbbf24" : "#ca8a04"}
        stroke="#78350f"
        strokeWidth="1.2"
      />
      {sky.lampsOn ? (
        <rect x="149" y="127.5" width="8.5" height="2" fill="#fffbeb" />
      ) : (
        <rect x="149" y="124.5" width="6" height="1.5" fill="#fde68a" opacity="0.55" />
      )}
      <rect x="162" y="120" width="36" height="20" fill="#0f172a" stroke="#334155" strokeWidth="2" />
      <rect x="166" y="124" width="28" height="12" fill="#38bdf8" opacity="0.78" className="anim-screen" />
      <rect x="204" y="118" width="42" height="22" fill="#0f172a" stroke="#334155" strokeWidth="2" />
      <rect x="208" y="122" width="34" height="14" fill="#34d399" opacity="0.85" className="anim-screen" />
      <rect x="252" y="120" width="36" height="20" fill="#0f172a" stroke="#334155" strokeWidth="2" />
      <rect x="256" y="124" width="28" height="12" fill="#a78bfa" opacity="0.78" className="anim-screen" />
      <rect x="294" y="132" width="9" height="9" fill="#f8fafc" stroke="#334155" strokeWidth="1.5" />
      <rect x="296" y="134" width="5" height="4" fill="#78350f" />
      <rect x="297" y="127" width="2" height="4" fill="#e2e8f0" className="anim-steam" />

      {/* Corner ficus plant */}
      <rect x="38" y="256" width="28" height="5" fill="rgba(2,6,23,0.45)" />
      <rect x="40" y="236" width="24" height="22" fill="#c2410c" stroke="#431407" strokeWidth="2" />
      <rect x="38" y="234" width="28" height="5" fill="#ea580c" stroke="#431407" strokeWidth="1.5" />
      <rect x="34" y="216" width="36" height="20" fill="#15803d" />
      <rect x="40" y="206" width="24" height="16" fill="#22c55e" />
      <rect x="46" y="210" width="6" height="6" fill="#86efac" opacity="0.6" />

      {/* ============================================================
          ROOM 2 (Top-Mid-Left): SALA DE REUNIONES (x: 430..802)
      ============================================================ */}
      <rect
        x="430"
        y="22"
        width="372"
        height="272"
        fill="url(#meetingTiles)"
        stroke={meetingActive ? "#818cf8" : "#475569"}
        strokeWidth={meetingActive ? "3.5" : "3"}
      />
      <rect x="432" y="24" width="368" height="44" fill="#172033" />
      {[440, 450, 460, 720, 730, 740].map((sx) => (
        <rect key={sx} x={sx} y="28" width="5" height="36" fill="#473326" opacity="0.7" />
      ))}
      <rect x="432" y="66" width="368" height="6" fill="#475569" />
      <rect x="432" y="72" width="368" height="5" fill="rgba(2,6,23,0.45)" />
      {/* Doorway (center x = 616) — 100% clear */}
      <rect x="582" y="290" width="68" height="8" fill="url(#hallTiles)" />
      <rect x="578" y="288" width="5" height="10" fill="#64748b" />
      <rect x="649" y="288" width="5" height="10" fill="#64748b" />

      <rect x="492" y="102" width="248" height="148" fill="#1e1b4b" opacity="0.38" stroke="#6366f1" strokeWidth="1.5" />

      {/* Presentation Screen (Acuerdos y Chat — whole room interactive via OfficeRoomHotspots) */}
      <g>
        <rect x="540" y="26" width="152" height="38" fill="#0f172a" stroke="#64748b" strokeWidth="3" />
        <rect x="550" y="33" width="68" height="5" fill="#818cf8" className="anim-screen" />
        <rect x="550" y="42" width="110" height="4" fill="#38bdf8" />
        <rect x="550" y="50" width="88" height="4" fill="#34d399" />
        <rect x="658" y="33" width="24" height="14" fill="#1e293b" stroke="#475569" strokeWidth="1" />
        <rect x="662" y="37" width="16" height="6" fill="#fbbf24" className="anim-screen" />
      </g>

      {/* Real-time Wall Clock in Meeting Room */}
      <g transform="translate(772, 46)">
        <rect x="-12" y="-12" width="24" height="24" fill="#f8fafc" stroke="#475569" strokeWidth="3" />
        <rect x="-1" y="-9.5" width="2" height="2" fill="#94a3b8" />
        <rect x="-1" y="7.5" width="2" height="2" fill="#94a3b8" />
        <rect x="-9.5" y="-1" width="2" height="2" fill="#94a3b8" />
        <rect x="7.5" y="-1" width="2" height="2" fill="#94a3b8" />
        <line x1="0" y1="0" x2={hourX} y2={hourY} stroke="#0f172a" strokeWidth="2.2" strokeLinecap="square" />
        <line x1="0" y1="0" x2={minX} y2={minY} stroke="#ef4444" strokeWidth="1.6" strokeLinecap="square" />
        <rect x="-1.5" y="-1.5" width="3" height="3" fill="#0f172a" />
      </g>

      {/* Conference Table + laptop + donuts (widened to match spacious Δx=192px chairs while keeping 68px side walkways!) */}
      <rect x="508" y="196" width="216" height="7" fill="rgba(2,6,23,0.48)" />
      <rect x="508" y="150" width="216" height="46" fill="#6b4423" stroke="#2d1b0e" strokeWidth="3" />
      <rect x="514" y="154" width="204" height="8" fill="#8a5a32" />
      <rect x="526" y="164" width="24" height="14" fill="#1e293b" stroke="#475569" strokeWidth="1.5" />
      <rect x="529" y="167" width="18" height="8" fill="#38bdf8" opacity="0.6" />
      <rect x="600" y="161" width="32" height="23" fill="#f1f5f9" stroke="#64748b" strokeWidth="1.5" />
      <rect x="604" y="165" width="10" height="10" fill="#f472b6" />
      <rect x="607" y="168" width="4" height="4" fill="#f1f5f9" />
      <rect x="617" y="169" width="10" height="10" fill="#fbbf24" />
      <rect x="620" y="172" width="4" height="4" fill="#f1f5f9" />
      <rect x="668" y="164" width="22" height="14" fill="#bae6fd" stroke="#0369a1" strokeWidth="1.5" />
      <rect x="698" y="168" width="9" height="9" fill="#f8fafc" stroke="#334155" strokeWidth="1.5" />

      {MEETING_CHAIRS.map((c, idx) => (
        <g key={idx} transform={`translate(${c.x}, ${c.y})`}>
          <rect x="-15" y="-10" width="30" height="22" fill="#334155" stroke="#0f172a" strokeWidth="2" />
          <rect x="-11" y="-6" width="22" height="14" fill="#475569" />
          <rect x="-11" y="-6" width="22" height="3" fill="#64748b" />
        </g>
      ))}

      {/* ============================================================
          ROOM 3 (Top-Mid-Right): SEGURIDAD · SOC (x: 818..1156)
      ============================================================ */}
      <g>
        <rect
          x="818"
          y="22"
          width="338"
          height="272"
          fill="url(#securityTiles)"
          stroke={securityActive ? "#f43f5e" : "#475569"}
          strokeWidth={securityActive ? "3.5" : "3"}
        />
        <rect x="820" y="24" width="334" height="44" fill="#211018" />
        <rect x="820" y="66" width="334" height="6" fill="#be123c" />
        <rect x="820" y="72" width="334" height="5" fill="rgba(2,6,23,0.48)" />
        {/* Doorway (center x = 988) — 100% clear */}
        <rect x="954" y="290" width="68" height="8" fill="url(#hallTiles)" />
        <rect x="950" y="288" width="5" height="10" fill="#be123c" />
        <rect x="1021" y="288" width="5" height="10" fill="#be123c" />

        {/* Wall SOC Threat & Shield Radar Monitor */}
        <rect x="952" y="26" width="186" height="40" fill="#090d16" stroke="#475569" strokeWidth="2.5" />
        {/* Glowing pixel shield icon on monitor */}
        <rect x="962" y="32" width="20" height="20" fill="#1e293b" stroke="#f43f5e" strokeWidth="1.5" />
        <rect x="967" y="36" width="10" height="10" fill="#10b981" className="anim-screen" />
        <rect x="970" y="39" width="4" height="4" fill="#ecfdf5" />
        {/* Threat scan waveform bars */}
        <rect x="992" y="34" width="58" height="4" fill="#f43f5e" className="anim-screen" />
        <rect x="992" y="42" width="84" height="4" fill="#fbbf24" />
        <rect x="992" y="50" width="68" height="4" fill="#34d399" />
        {/* Live status beacon LEDs */}
        <rect x="1096" y="34" width="8" height="8" fill="#34d399" className="anim-led-a" />
        <rect x="1108" y="34" width="8" height="8" fill="#f59e0b" className="anim-led-b" />
        <rect x="1120" y="34" width="8" height="8" fill="#f43f5e" className="anim-led-a" />
        <rect x="1096" y="48" width="32" height="5" fill="#334155" />

        {/* Dark crimson/amber SOC floor rug */}
        <rect x="886" y="128" width="232" height="118" fill="#4c0519" opacity="0.52" stroke="#f43f5e" strokeWidth="2" />
        <rect x="894" y="136" width="216" height="102" fill="none" stroke="#fda4af" strokeWidth="1" opacity="0.32" />

        {/* Left Wall Security Audit Server Rack + Encrypted Key Vault */}
        <rect x="832" y="96" width="34" height="62" fill="#0f172a" stroke="#475569" strokeWidth="2" />
        <rect x="836" y="102" width="26" height="10" fill="#1e293b" />
        <rect x="839" y="105" width="4" height="4" fill="#f43f5e" className="anim-led-a" />
        <rect x="846" y="105" width="4" height="4" fill="#fbbf24" className="anim-led-b" />
        <rect x="836" y="118" width="26" height="10" fill="#1e293b" />
        <rect x="839" y="121" width="4" height="4" fill="#34d399" className="anim-led-b" />
        <rect x="846" y="121" width="4" height="4" fill="#38bdf8" className="anim-led-a" />
        <rect x="836" y="134" width="26" height="10" fill="#1e293b" />
        <rect x="839" y="137" width="4" height="4" fill="#f59e0b" className="anim-led-a" />
        {/* Key Vault */}
        <rect x="832" y="212" width="32" height="32" fill="#1e293b" stroke="#f59e0b" strokeWidth="2" />
        <rect x="843" y="223" width="10" height="10" fill="#f59e0b" stroke="#0f172a" strokeWidth="1.5" />
        <rect x="847" y="227" width="2" height="2" fill="#0f172a" />

        {/* Dual-Station SOC Desk (left = resident Security NPC x=924, right = active security agent seat x=1054!) */}
        <rect x="890" y="146" width="218" height="6" fill="rgba(2,6,23,0.52)" />
        <rect x="890" y="106" width="218" height="40" fill="#334155" stroke="#0f172a" strokeWidth="3" />
        <rect x="894" y="110" width="210" height="7" fill="#475569" />
        {/* Left Security Monitor (NPC) */}
        <rect x="902" y="114" width="44" height="22" fill="#090d16" stroke="#64748b" strokeWidth="2" />
        <rect x="906" y="118" width="36" height="14" fill="#be123c" opacity="0.82" className="anim-screen" />
        <rect x="910" y="121" width="18" height="2" fill="#fecdd3" />
        <rect x="910" y="126" width="24" height="2" fill="#fbbf24" />
        {/* Center Alert Beacon */}
        <rect x="984" y="117" width="14" height="14" fill="#0f172a" stroke="#f59e0b" strokeWidth="1.5" />
        <rect x="987" y="120" width="8" height="8" fill={securityActive ? "#f43f5e" : "#10b981"} className="anim-led-a" />
        {/* Right Audit Monitor (Active Security Agent bay) */}
        <rect x="1030" y="114" width="48" height="22" fill="#090d16" stroke="#64748b" strokeWidth="2" />
        <rect x="1034" y="118" width="40" height="14" fill={securityActive ? "#991b1b" : "#1e293b"} className={securityActive ? "anim-screen" : ""} />
        <rect x="1038" y="121" width="22" height="2" fill="#fbbf24" />
        <rect x="1038" y="126" width="16" height="2" fill="#34d399" />
        {/* Chair for active security agent */}
        <rect x="1039" y="170" width="30" height="20" fill="#334155" stroke="#0f172a" strokeWidth="2" />
        <rect x="1043" y="173" width="22" height="12" fill="#475569" />

        <PixelSecurityNpc />
      </g>

      {/* ============================================================
          ROOM 4 (Top-Right): DESPACHO DE CONTABILIDAD (x: 1172..1498)
      ============================================================ */}
      <g>
        <rect
          x="1172"
          y="22"
          width="326"
          height="272"
          fill="url(#accountingTiles)"
          stroke="#475569"
          strokeWidth="3"
        />
        <rect x="1174" y="24" width="322" height="44" fill="#0c241e" />
        <rect x="1174" y="66" width="322" height="6" fill="#059669" />
        <rect x="1174" y="72" width="322" height="5" fill="rgba(2,6,23,0.45)" />
        {/* Doorway (center x = 1334) — 100% clear */}
        <rect x="1300" y="290" width="68" height="8" fill="url(#hallTiles)" />
        <rect x="1296" y="288" width="5" height="10" fill="#059669" />
        <rect x="1367" y="288" width="5" height="10" fill="#059669" />

        {/* Emerald rug */}
        <rect x="1236" y="128" width="214" height="118" fill="#064e3b" opacity="0.62" stroke="#10b981" strokeWidth="2" />
        <rect x="1244" y="136" width="198" height="102" fill="none" stroke="#34d399" strokeWidth="1" opacity="0.35" />

        {/* Financial Bar Chart Board */}
        <rect x="1318" y="26" width="166" height="40" fill="#020617" stroke="#334155" strokeWidth="2.5" />
        <rect x="1328" y="48" width="12" height="12" fill="#38bdf8" className="anim-screen" />
        <rect x="1346" y="40" width="12" height="20" fill="#34d399" className="anim-screen" />
        <rect x="1364" y="44" width="12" height="16" fill="#fb923c" className="anim-screen" />
        <rect x="1382" y="34" width="12" height="26" fill="#a78bfa" className="anim-screen" />
        <rect x="1400" y="38" width="12" height="22" fill="#f472b6" className="anim-screen" />
        <rect x="1424" y="34" width="48" height="6" fill="#34d399" />
        <rect x="1424" y="44" width="38" height="4" fill="#94a3b8" />
        <rect x="1424" y="52" width="44" height="4" fill="#fbbf24" />

        {/* Accounting Desk + Classic Emerald Banker Lamp + Calculator + Gold Coins */}
        <rect x="1258" y="152" width="168" height="6" fill="rgba(2,6,23,0.48)" />
        <rect x="1258" y="112" width="168" height="40" fill="#5c3a21" stroke="#2d1b0e" strokeWidth="3" />
        <rect x="1262" y="116" width="160" height="8" fill="#7c4f2b" />
        {/* Banker's lamp at (1273, 120): brass pedestal + curved emerald glass shade */}
        <rect x="1268" y="126" width="10" height="3.5" fill="#d97706" stroke="#451a03" strokeWidth="1.1" />
        <rect x="1271.5" y="121.5" width="3" height="5" fill="#fbbf24" />
        <rect
          x="1265"
          y="114"
          width="16"
          height="8"
          rx="1.5"
          fill={sky.lampsOn ? "#10b981" : "#059669"}
          stroke="#064e3b"
          strokeWidth="1.4"
        />
        <rect
          x="1267"
          y="115.2"
          width="12"
          height="2"
          fill={sky.lampsOn ? "#6ee7b7" : "#34d399"}
          opacity={sky.lampsOn ? 0.9 : 0.45}
        />
        {sky.lampsOn && <rect x="1267" y="120" width="12" height="2" fill="#d1fae5" />}
        <rect x="1264.5" y="116" width="1.8" height="4" fill="#fbbf24" />
        <rect x="1279.7" y="116" width="1.8" height="4" fill="#fbbf24" />
        <rect x="1316" y="117" width="52" height="23" fill="#0f172a" stroke="#334155" strokeWidth="2" />
        <rect x="1320" y="121" width="44" height="15" fill="#10b981" opacity="0.82" className="anim-screen" />
        <rect x="1324" y="124" width="16" height="2" fill="#d1fae5" />
        <rect x="1324" y="129" width="28" height="2" fill="#6ee7b7" />
        <rect x="1286" y="126" width="20" height="15" fill="#e2e8f0" stroke="#334155" strokeWidth="1.5" />
        <rect x="1289" y="128" width="14" height="4" fill="#10b981" />
        <rect x="1384" y="128" width="14" height="6" fill="#fbbf24" stroke="#92400e" strokeWidth="1" />
        <rect x="1384" y="123" width="14" height="6" fill="#fde047" stroke="#92400e" strokeWidth="1" />
        <rect x="1400" y="130" width="14" height="6" fill="#fbbf24" stroke="#92400e" strokeWidth="1" />

        {/* Filing cabinet + safe */}
        <rect x="1184" y="98" width="32" height="52" fill="#334155" stroke="#0f172a" strokeWidth="2" />
        <rect x="1190" y="106" width="20" height="9" fill="#475569" />
        <rect x="1197" y="110" width="6" height="2" fill="#cbd5e1" />
        <rect x="1190" y="121" width="20" height="9" fill="#475569" />
        <rect x="1197" y="125" width="6" height="2" fill="#cbd5e1" />
        <rect x="1190" y="136" width="20" height="8" fill="#475569" />
        <rect x="1184" y="218" width="32" height="32" fill="#1e293b" stroke="#64748b" strokeWidth="2.5" />
        <rect x="1195" y="229" width="10" height="10" fill="#94a3b8" stroke="#0f172a" strokeWidth="1.5" />
        <rect x="1199" y="233" width="2" height="2" fill="#34d399" />

        <PixelAccountantNpc />

        <rect x="1460" y="232" width="24" height="22" fill="#c2410c" stroke="#431407" strokeWidth="2" />
        <rect x="1454" y="212" width="36" height="22" fill="#15803d" />
        <rect x="1462" y="202" width="20" height="16" fill="#22c55e" />
      </g>

      {/* ============================================================
          ROOM 5 (Bottom-Left): ZONA DE DESARROLLO · WORKTREES (x: 22..656)
          Wide open vertical entry aisle (x: 178..294) directly below doorway (x = 234)!
      ============================================================ */}
      <rect x="22" y="344" width="634" height="334" fill="url(#woodPlanks)" stroke="#475569" strokeWidth="3" />
      <rect x="24" y="346" width="630" height="28" fill="#1e293b" />
      <rect x="24" y="372" width="630" height="4" fill="#5c3a21" />
      <rect x="24" y="376" width="630" height="4" fill="rgba(2,6,23,0.4)" />
      {/* Doorway (center x = 234) opening directly into clear vertical aisle! */}
      <rect x="200" y="340" width="68" height="8" fill="url(#hallTiles)" />
      <rect x="196" y="338" width="5" height="10" fill="#7c4f2b" />
      <rect x="267" y="338" width="5" height="10" fill="#7c4f2b" />

      {/* Subtle woven entry mat along the clear vertical walkway */}
      <rect x="208" y="384" width="52" height="270" fill="#1e293b" opacity="0.28" />
      <rect x="214" y="388" width="40" height="262" fill="none" stroke="#38bdf8" strokeWidth="1" opacity="0.18" />

      {/* Interior Sprint / System Architecture Board on Desarrollo hallway-facing wall */}
      <g transform="translate(298, 350)">
        <rect x="0" y="0" width="136" height="18" fill="#0f172a" stroke="#334155" strokeWidth="1.5" />
        {/* Mini architecture diagram (left) */}
        <rect x="6" y="4" width="14" height="10" fill="#1e293b" stroke="#38bdf8" strokeWidth="1" />
        <rect x="20" y="8" width="8" height="2" fill="#64748b" />
        <rect x="28" y="4" width="14" height="10" fill="#1e293b" stroke="#a78bfa" strokeWidth="1" />
        <rect x="42" y="8" width="8" height="2" fill="#64748b" />
        <rect x="50" y="4" width="14" height="10" fill="#1e293b" stroke="#34d399" strokeWidth="1" />
        {/* Build / Sprint metrics strip (right) */}
        <rect x="74" y="4" width="4" height="4" fill="#34d399" className="anim-led-a" />
        <rect x="81" y="5" width="22" height="2" fill="#94a3b8" />
        <rect x="74" y="10" width="4" height="4" fill="#38bdf8" className="anim-led-b" />
        <rect x="81" y="11" width="16" height="2" fill="#64748b" />
        <rect x="108" y="4" width="22" height="10" fill="#1e293b" stroke="#475569" strokeWidth="1" />
        <rect x="111" y="9" width="3" height="3" fill="#38bdf8" />
        <rect x="116" y="7" width="3" height="5" fill="#34d399" />
        <rect x="121" y="6" width="3" height="6" fill="#fbbf24" />
        <rect x="126" y="8" width="2" height="4" fill="#a78bfa" />
      </g>

      {/* Neon Git-Branch Wall Art on top-right wall */}
      <g transform="translate(454, 350)">
        <rect x="0" y="0" width="150" height="18" fill="#0f172a" stroke="#334155" strokeWidth="1.5" />
        <rect x="12" y="8" width="126" height="2" fill="#34d399" />
        <rect x="44" y="4" width="48" height="2" fill="#38bdf8" />
        <rect x="42" y="6" width="2" height="2" fill="#38bdf8" />
        <rect x="92" y="6" width="2" height="2" fill="#38bdf8" />
        <rect x="70" y="12" width="44" height="2" fill="#c084fc" />
        <rect x="68" y="10" width="2" height="2" fill="#c084fc" />
        <rect x="114" y="10" width="2" height="2" fill="#c084fc" />
        <rect x="10" y="6.5" width="5" height="5" fill="#34d399" />
        <rect x="65" y="2.5" width="5" height="5" fill="#38bdf8" />
        <rect x="92" y="10.5" width="5" height="5" fill="#c084fc" />
        <rect x="135" y="6.5" width="5" height="5" fill="#34d399" />
      </g>

      {/* Blinking Infra / DevOps Server Rack flush against right wall of Desarrollo */}
      <g transform="translate(610, 396)">
        <rect x="0" y="62" width="34" height="5" fill="rgba(2,6,23,0.5)" />
        <rect
          x="0"
          y="0"
          width="34"
          height="64"
          fill="#0f172a"
          stroke={infraActive ? "#22d3ee" : "#475569"}
          strokeWidth={infraActive ? "2.5" : "2"}
        />
        <rect x="4" y="6" width="26" height="11" fill="#1e293b" />
        <rect x="7" y="9" width="4" height="4" fill={infraActive ? "#22d3ee" : "#34d399"} className="anim-led-a" />
        <rect x="14" y="9" width="4" height="4" fill={infraActive ? "#34d399" : "#38bdf8"} className="anim-led-b" />
        <rect x="21" y="10" width="6" height="2" fill={infraActive ? "#38bdf8" : "#475569"} />
        <rect x="4" y="22" width="26" height="11" fill="#1e293b" />
        <rect x="7" y="25" width="4" height="4" fill={infraActive ? "#fbbf24" : "#38bdf8"} className="anim-led-b" />
        <rect x="14" y="25" width="4" height="4" fill="#34d399" className="anim-led-a" />
        <rect x="21" y="26" width="6" height="2" fill={infraActive ? "#22d3ee" : "#475569"} />
        <rect x="4" y="38" width="26" height="11" fill="#1e293b" />
        <rect x="7" y="41" width="4" height="4" fill={infraActive ? "#22d3ee" : "#fbbf24"} className="anim-led-a" />
        <rect x="14" y="41" width="4" height="4" fill={infraActive ? "#fbbf24" : "#f472b6"} className="anim-led-b" />
        <rect x="6" y="54" width="22" height="4" fill="#334155" />
      </g>

      {/* 6 Developer Workstations (124px wide each, leaving crisp clear entry aisle!) */}
      {DESK_BAYS.map((bay, idx) => {
        const active = occupiedDeskIndices.has(idx);
        const lampLit = active || sky.lampsOn;
        return (
          <g key={idx} transform={`translate(${bay.desk.x}, ${bay.desk.y})`}>
            <rect x="-62" y="14" width="124" height="6" fill="rgba(2,6,23,0.48)" />
            <rect x="-58" y="10" width="6" height="8" fill="#334155" />
            <rect x="52" y="10" width="6" height="8" fill="#334155" />
            <rect x="-62" y="-24" width="124" height="38" fill="#6b4423" stroke="#2d1b0e" strokeWidth="3" />
            <rect x="-58" y="-20" width="116" height="7" fill="#8c5a30" />
            {/* Dual monitors */}
            <rect x="-41" y="-19" width="37" height="22" fill="#0f172a" stroke="#334155" strokeWidth="2" />
            <rect
              x="-37"
              y="-15"
              width="29"
              height="14"
              fill={active ? "#0c4a6e" : "#1e293b"}
              className={active ? "anim-screen" : ""}
            />
            {active && (
              <>
                <rect x="-34" y="-12" width="16" height="2" fill="#38bdf8" />
                <rect x="-34" y="-8" width="22" height="2" fill="#a78bfa" />
                <rect x="-34" y="-4" width="14" height="2" fill="#34d399" />
              </>
            )}
            <rect x="4" y="-19" width="37" height="22" fill="#0f172a" stroke="#334155" strokeWidth="2" />
            <rect
              x="8"
              y="-15"
              width="29"
              height="14"
              fill={active ? "#312e81" : "#1e293b"}
              className={active ? "anim-screen" : ""}
            />
            {active && (
              <>
                <rect x="11" y="-12" width="18" height="2" fill="#818cf8" />
                <rect x="11" y="-8" width="12" height="2" fill="#f472b6" />
                <rect x="11" y="-4" width="21" height="2" fill="#38bdf8" />
              </>
            )}
            <rect x="-18" y="5" width="32" height="6" fill="#cbd5e1" stroke="#334155" strokeWidth="1.5" />
            <rect x="-15" y="7" width="26" height="2.5" fill="#475569" />
            <rect x="18" y="4" width="13" height="8" fill="#1e293b" />
            <rect x="21" y="6" width="5" height="5" fill="#e2e8f0" />
            {/* Mini desk task lamp at (44, -11) */}
            <rect x="45" y="-3" width="8" height="3" fill="#334155" stroke="#0f172a" strokeWidth="1" />
            <rect x="48" y="-8" width="2" height="5" fill="#94a3b8" />
            <polygon
              points="44,-8 54,-8 52,-14 46,-14"
              fill={active ? "#fcd34d" : sky.lampsOn ? "#d97706" : "#64748b"}
              stroke={lampLit ? "#78350f" : "#334155"}
              strokeWidth="1.1"
            />
            {lampLit ? (
              <rect
                x="45.5"
                y="-9.2"
                width="7"
                height="1.8"
                fill={active ? "#fffbeb" : "#fde68a"}
                opacity={active ? 0.95 : 0.65}
              />
            ) : (
              <rect x="46.5" y="-13" width="5" height="1.5" fill="#94a3b8" />
            )}
            {idx % 2 === 0 ? (
              <g transform="translate(-54, -10)">
                <rect x="0" y="4" width="8" height="7" fill="#c2410c" />
                <rect x="1" y="0" width="6" height="5" fill="#22c55e" />
              </g>
            ) : (
              <rect x="-53" y="-7" width="7" height="8" fill="#f8fafc" stroke="#334155" strokeWidth="1.2" />
            )}
            <rect x="-15" y="21" width="30" height="20" fill="#334155" stroke="#0f172a" strokeWidth="2" />
            <rect x="-11" y="24" width="22" height="12" fill="#475569" />
          </g>
        );
      })}

      {/* ============================================================
          ROOM 6 (Bottom-Mid-Left): QA & RELEASES · LAB TESTS (x: 672..954)
          Doorway on left (x = 736) opens into wide clear lane!
      ============================================================ */}
      <g>
        <rect
          x="672"
          y="344"
          width="282"
          height="334"
          fill="url(#qaTiles)"
          stroke={qaActive ? "#22d3ee" : "#475569"}
          strokeWidth={qaActive ? "3.5" : "3"}
        />
        <rect x="674" y="346" width="278" height="28" fill="#0d2230" />
        <rect x="674" y="372" width="278" height="4" fill="#0891b2" />
        <rect x="674" y="376" width="278" height="4" fill="rgba(2,6,23,0.42)" />
        {/* Doorway (center x = 736) — 100% clear vertical entry lane! */}
        <rect x="702" y="340" width="68" height="8" fill="url(#hallTiles)" />
        <rect x="698" y="338" width="5" height="10" fill="#0891b2" />
        <rect x="769" y="338" width="5" height="10" fill="#0891b2" />

        {/* Wall CI / Test Pipeline Status Board */}
        <rect x="802" y="349" width="138" height="22" fill="#090d16" stroke="#155e75" strokeWidth="2" />
        <rect x="810" y="354" width="12" height="12" fill="#10b981" className="anim-screen" />
        <rect x="828" y="354" width="12" height="12" fill="#10b981" />
        <rect x="846" y="354" width="12" height="12" fill="#22d3ee" className="anim-led-a" />
        <rect x="866" y="355" width="64" height="4" fill="#34d399" />
        <rect x="866" y="362" width="44" height="3" fill="#38bdf8" />

        {/* Cyan QA Lab Rug */}
        <rect x="702" y="480" width="226" height="122" fill="#083344" opacity="0.56" stroke="#06b6d4" strokeWidth="2" />
        <rect x="710" y="488" width="210" height="106" fill="none" stroke="#67e8f9" strokeWidth="1" opacity="0.3" />

        {/* QA Testing Workbench on right side (x: 774..942, y: 416..456 — Δx=114px between Active QA x=794 & Resident QA NPC x=908!) */}
        <rect x="774" y="456" width="168" height="6" fill="rgba(2,6,23,0.48)" />
        <rect x="774" y="416" width="168" height="40" fill="#334155" stroke="#0f172a" strokeWidth="3" />
        <rect x="778" y="420" width="160" height="7" fill="#475569" />
        {/* Left QA Monitor (Active QA agent bay at x=794) */}
        <rect x="778" y="424" width="46" height="22" fill="#090d16" stroke="#22d3ee" strokeWidth="1.8" />
        <rect x="782" y="428" width="38" height="14" fill={qaActive ? "#0e7490" : "#1e293b"} className={qaActive ? "anim-screen" : ""} />
        <rect x="786" y="431" width="22" height="2" fill="#34d399" />
        <rect x="786" y="436" width="16" height="2" fill="#67e8f9" />
        {/* Right QA Monitor (Resident QA Specialist NPC at x=908) */}
        <rect x="884" y="424" width="48" height="22" fill="#090d16" stroke="#22d3ee" strokeWidth="1.8" />
        <rect x="888" y="428" width="40" height="14" fill="#155e75" className="anim-screen" />
        <rect x="892" y="431" width="22" height="2" fill="#a7f3d0" />
        <rect x="892" y="436" width="28" height="2" fill="#34d399" />
        {/* Test device phone/tablet on desk */}
        <rect x="846" y="432" width="12" height="14" fill="#0f172a" stroke="#64748b" strokeWidth="1.2" />
        <rect x="848" y="434" width="8" height="9" fill="#38bdf8" opacity="0.7" />
        {/* Chair for active QA agent */}
        <rect x="779" y="474" width="30" height="20" fill="#334155" stroke="#0f172a" strokeWidth="2" />
        <rect x="783" y="477" width="22" height="12" fill="#475569" />

        <PixelQaNpc />

        {/* Potted plant bottom-left of QA */}
        <rect x="688" y="630" width="22" height="20" fill="#c2410c" stroke="#431407" strokeWidth="2" />
        <rect x="683" y="612" width="32" height="20" fill="#15803d" />
        <rect x="690" y="604" width="18" height="14" fill="#22c55e" />
      </g>

      {/* ============================================================
          ROOM 7 (Bottom-Mid-Right): DESPACHO RRHH · CONTRATACIÓN (x: 970..1216)
          Clear 80px reception foyer inside doorway before recruiter desk!
      ============================================================ */}
      <g>
        <rect
          x="970"
          y="344"
          width="246"
          height="334"
          fill="url(#hrTiles)"
          stroke="#475569"
          strokeWidth="3"
        />
        <rect x="972" y="346" width="242" height="28" fill="#1e1535" />
        <rect x="972" y="372" width="242" height="4" fill="#7c3aed" />
        <rect x="972" y="376" width="242" height="4" fill="rgba(2,6,23,0.4)" />
        {/* Doorway (center x = 1093) — 80px open reception foyer below! */}
        <rect x="1059" y="340" width="68" height="8" fill="url(#hallTiles)" />
        <rect x="1055" y="338" width="5" height="10" fill="#7c3aed" />
        <rect x="1126" y="338" width="5" height="10" fill="#7c3aed" />

        {/* Talent CV Pinboard on top-right wall */}
        <rect x="1136" y="349" width="70" height="22" fill="#0f172a" stroke="#4c1d95" strokeWidth="2" />
        <rect x="1142" y="353" width="16" height="14" fill="#38bdf8" />
        <rect x="1163" y="353" width="16" height="14" fill="#fb923c" />
        <rect x="1184" y="353" width="16" height="14" fill="#34d399" />

        {/* Plush Violet HR Carpet */}
        <rect x="996" y="458" width="194" height="136" fill="#2e1065" opacity="0.62" stroke="#a855f7" strokeWidth="2" />
        <rect x="1004" y="466" width="178" height="120" fill="none" stroke="#c084fc" strokeWidth="1" opacity="0.32" />

        {/* HR Recruiter Desk positioned cleanly after reception foyer */}
        <rect x="1018" y="506" width="150" height="6" fill="rgba(2,6,23,0.48)" />
        <rect x="1018" y="468" width="150" height="38" fill="#5c3a21" stroke="#2d1b0e" strokeWidth="3" />
        <rect x="1022" y="472" width="142" height="7" fill="#7c4f2b" />
        <rect x="1070" y="474" width="46" height="22" fill="#0f172a" stroke="#334155" strokeWidth="2" />
        <rect x="1074" y="478" width="38" height="14" fill="#a855f7" opacity="0.82" className="anim-screen" />
        <rect x="1028" y="480" width="24" height="16" fill="#fef3c7" stroke="#92400e" strokeWidth="1.5" />
        <rect x="1032" y="484" width="16" height="3" fill="#7c3aed" />
        <rect x="1132" y="482" width="12" height="12" fill="#f8fafc" stroke="#334155" strokeWidth="1.5" />
        <rect x="1135" y="485" width="6" height="6" fill="#c084fc" />
        <rect x="1150" y="484" width="8" height="10" fill="#38bdf8" stroke="#0c4a6e" strokeWidth="1.2" />
        <rect x="1151" y="479" width="6" height="5" fill="#f472b6" />

        <PixelRecruiterNpc />

        {/* Potted plant bottom-right of RRHH */}
        <rect x="1178" y="630" width="22" height="20" fill="#c2410c" stroke="#431407" strokeWidth="2" />
        <rect x="1173" y="612" width="32" height="20" fill="#15803d" />
        <rect x="1180" y="604" width="18" height="14" fill="#22c55e" />
      </g>

      {/* ============================================================
          ROOM 8 (Bottom-Right): ZONA CAFÉ & DESCANSO (x: 1232..1498)
          COMPLETELY CLEAR ENTRYWAY (x: 1244..1356, y: 376..470) — ZERO obstacles in front of door!
      ============================================================ */}
      <rect x="1232" y="344" width="266" height="334" fill="url(#cafeTiles)" stroke="#475569" strokeWidth="3" />
      <rect x="1234" y="346" width="262" height="28" fill="#291d17" />
      <rect x="1234" y="372" width="262" height="4" fill="#785038" />
      <rect x="1234" y="376" width="262" height="4" fill="rgba(2,6,23,0.4)" />
      {/* Doorway (center x = 1298) on left side — 100% OPEN FLOOR directly inside! */}
      <rect x="1264" y="340" width="68" height="8" fill="url(#hallTiles)" />
      <rect x="1260" y="338" width="5" height="10" fill="#9a3412" />
      <rect x="1331" y="338" width="5" height="10" fill="#9a3412" />

      {/* Interior Café Wood Shelf (coffee jars, ceramic mugs & mini herb pot on hallway-facing wall) */}
      <g transform="translate(1344, 350)">
        <rect x="0" y="0" width="62" height="18" fill="#1f1612" stroke="#785038" strokeWidth="1.5" />
        <rect x="3" y="12" width="56" height="2.5" fill="#9a6539" />
        {/* Coffee bean canisters */}
        <rect x="6" y="5" width="8" height="7" fill="#92400e" stroke="#451a03" strokeWidth="1" />
        <rect x="7" y="4" width="6" height="2" fill="#d97706" />
        <rect x="17" y="6" width="7" height="6" fill="#b45309" stroke="#451a03" strokeWidth="1" />
        <rect x="18" y="5" width="5" height="1.5" fill="#fde68a" />
        {/* Ceramic mugs */}
        <rect x="29" y="7" width="6" height="5" fill="#f8fafc" stroke="#334155" strokeWidth="1" />
        <rect x="38" y="7" width="6" height="5" fill="#fbbf24" stroke="#92400e" strokeWidth="1" />
        {/* Mini shelf plant */}
        <rect x="49" y="8" width="7" height="4" fill="#c2410c" />
        <rect x="48" y="4" width="9" height="4" fill="#22c55e" />
        <rect x="50" y="3" width="5" height="2" fill="#86efac" opacity="0.7" />
      </g>

      {/* Café Menu Chalkboard on top-right wall */}
      <rect x="1414" y="349" width="74" height="22" fill="#0f172a" stroke="#92400e" strokeWidth="2" />
      <rect x="1420" y="354" width="34" height="3" fill="#fde047" />
      <rect x="1420" y="360" width="50" height="2.5" fill="#e2e8f0" opacity="0.8" />
      <rect x="1420" y="365" width="38" height="2.5" fill="#fb923c" />

      {/* Water Cooler neatly tucked against top wall to the right of doorway (with rising bubbles!) */}
      <g transform="translate(1378, 386)">
        <rect x="-1" y="28" width="20" height="5" fill="rgba(2,6,23,0.45)" />
        <rect x="0" y="12" width="18" height="20" fill="#e2e8f0" stroke="#334155" strokeWidth="2" />
        <rect x="3" y="1" width="12" height="12" fill="#38bdf8" opacity="0.85" stroke="#0284c7" strokeWidth="1.5" />
        <rect x="5" y="3" width="3" height="6" fill="#e0f2fe" opacity="0.7" />
        <rect x="9" y="8" width="2" height="2" fill="#ffffff" className="anim-bubble" />
        <rect x="4" y="18" width="4" height="3" fill="#ef4444" />
        <rect x="10" y="18" width="4" height="3" fill="#3b82f6" />
      </g>

      {/* Warm cozy bistro rug in open center of Zona Café (pendant glow rendered in office-light-layer) */}
      <rect x="1262" y="446" width="142" height="146" fill="#7c2d12" opacity="0.34" stroke="#fb923c" strokeWidth="1.5" />
      <rect x="1270" y="454" width="126" height="130" fill="none" stroke="#fdba74" strokeWidth="1" opacity="0.3" />

      {/* Vertical Chrome Espresso & Pastry Counter flush against RIGHT wall (completely clear of doorway!) */}
      <rect x="1424" y="524" width="62" height="6" fill="rgba(2,6,23,0.48)" />
      <rect x="1424" y="394" width="62" height="130" fill="#573926" stroke="#29180d" strokeWidth="3" />
      <rect x="1428" y="398" width="10" height="122" fill="#785038" />
      {/* Chrome Espresso Machine on upper counter */}
      <rect x="1442" y="408" width="36" height="34" fill="#cbd5e1" stroke="#1e293b" strokeWidth="2" />
      <rect x="1448" y="414" width="24" height="12" fill="#1e293b" />
      <rect x="1451" y="417" width="5" height="4" fill="#34d399" />
      <rect x="1460" y="417" width="5" height="4" fill="#ef4444" />
      <rect x="1456" y="430" width="8" height="7" fill="#f8fafc" />
      <rect x="1456" y="400" width="3" height="6" fill="#e2e8f0" className="anim-steam" />
      <rect x="1463" y="396" width="3" height="6" fill="#cbd5e1" className="anim-steam" />
      {/* Glass Pastry Dome on lower counter */}
      <rect x="1444" y="464" width="32" height="28" fill="#bae6fd" opacity="0.45" stroke="#e0f2fe" strokeWidth="1.5" />
      <rect x="1449" y="476" width="10" height="9" fill="#f59e0b" />
      <rect x="1462" y="475" width="10" height="10" fill="#f472b6" />
      <rect x="1465" y="478" width="4" height="3" fill="#ffffff" opacity="0.6" />
      {/* Ceramic Mug stack */}
      <rect x="1450" y="502" width="9" height="9" fill="#f8fafc" stroke="#334155" strokeWidth="1.5" />
      <rect x="1464" y="504" width="9" height="9" fill="#fde047" stroke="#92400e" strokeWidth="1.5" />

      {/* Cat Food & Milk Bowls right below Espresso Counter */}
      <g transform="translate(1450, 542)">
        <rect x="-12" y="0" width="11" height="7" fill="#38bdf8" stroke="#0c4a6e" strokeWidth="1.5" />
        <rect x="-10" y="1" width="7" height="3" fill="#92400e" />
        <rect x="2" y="0" width="11" height="7" fill="#f472b6" stroke="#831843" strokeWidth="1.5" />
        <rect x="4" y="1" width="7" height="3" fill="#f8fafc" />
      </g>

      {/* Plush Tufted Lounge Sofa neatly placed along BOTTOM wall (completely clear of doorway!) */}
      <rect x="1282" y="660" width="102" height="5" fill="rgba(2,6,23,0.48)" />
      <rect x="1282" y="622" width="102" height="38" fill="#7c2d12" stroke="#431407" strokeWidth="3" />
      <rect x="1288" y="628" width="90" height="22" fill="#9a3412" />
      <rect x="1294" y="632" width="34" height="14" fill="#ea580c" opacity="0.55" />
      <rect x="1336" y="632" width="34" height="14" fill="#ea580c" opacity="0.55" />
      <rect x="1290" y="630" width="10" height="10" fill="#fde047" stroke="#92400e" strokeWidth="1" />
      <rect x="1364" y="630" width="10" height="10" fill="#38bdf8" stroke="#0c4a6e" strokeWidth="1" />

      {/* Playful Yarn Ball */}
      <g transform="translate(1404, 646)">
        <rect x="-6" y="-6" width="12" height="12" fill="#f472b6" stroke="#831843" strokeWidth="1.5" />
        <rect x="-4" y="-3" width="8" height="2" fill="#fbcfe8" />
        <rect x="-3" y="1" width="7" height="2" fill="#db2777" />
        <rect x="6" y="3" width="8" height="2" fill="#f472b6" />
      </g>

      {/* Plush Cat Cushion / Bed (bottom-right corner) */}
      <g transform="translate(1454, 644)">
        <rect x="-24" y="-12" width="48" height="26" fill="#4f46e5" stroke="#1e1b4b" strokeWidth="2.5" />
        <rect x="-19" y="-8" width="38" height="18" fill="#6366f1" />
        <rect x="-15" y="-5" width="30" height="12" fill="#4338ca" />
      </g>

      {/* Potted monstera plant (bottom-left corner) */}
      <rect x="1244" y="634" width="22" height="22" fill="#c2410c" stroke="#431407" strokeWidth="2" />
      <rect x="1239" y="614" width="32" height="22" fill="#15803d" />
      <rect x="1246" y="606" width="18" height="14" fill="#22c55e" />
      <rect x="1250" y="610" width="5" height="5" fill="#86efac" opacity="0.55" />

      {/* Subtle global ambient daylight/dusk/night wash (beneath cinematic lighting layer) */}
      <rect
        x="12"
        y="12"
        width={OFFICE_W - 24}
        height={OFFICE_H - 24}
        fill={sky.ambientTint}
        opacity={sky.ambientOpacity}
        style={{ pointerEvents: "none" }}
      />

      {/* Cinematic HD-2D Lighting Layer: smooth alpha-composited radial & linear light pools
          (standard alpha avoids Chromium/Brave GPU mix-blend-mode:screen orange flicker glitches!) */}
      <g
        className="office-light-layer"
        shapeRendering="geometricPrecision"
        style={{ pointerEvents: "none" }}
      >
        {/* Exterior window light shaft (Director north-facade window only — hallway walls have no sky windows) */}
        <g>
          {/* Director Office window beam */}
          <polygon
            points="168,69 272,69 322,202 122,202"
            fill={sky.windowShaftGrad}
            opacity={sky.windowShaftOuterOpacity}
          />
          <polygon
            points="180,69 260,69 296,174 148,174"
            fill={sky.windowShaftGrad}
            opacity={sky.windowShaftInnerOpacity}
          />
          <ellipse
            cx={220}
            cy={74}
            rx={52}
            ry={10}
            fill={isNight ? "url(#lightMonitorCyan)" : "url(#lightWarmCore)"}
            opacity={isNight ? 0.11 : 0.14}
          />
        </g>

        {/* Director Office: standing floor lamp cone + floor pool + warm shade core (dusk / night) */}
        {sky.lampsOn && (
          <g className="anim-lamp">
            <polygon
              points="366,213 390,213 410,264 344,264"
              fill="url(#lightLampCone)"
              opacity={isNight ? 0.18 : 0.12}
            />
            <polygon
              points="371,213 385,213 398,256 358,256"
              fill="url(#lightLampCone)"
              opacity={isNight ? 0.24 : 0.16}
            />
            <ellipse
              cx={378}
              cy={227}
              rx={28}
              ry={26}
              fill="url(#lightWarmPool)"
              opacity={isNight ? 0.34 : 0.22}
            />
            <ellipse
              cx={376}
              cy={246}
              rx={37}
              ry={23}
              fill="url(#lightWarmPool)"
              opacity={isNight ? 0.54 : 0.34}
            />
            <ellipse
              cx={378}
              cy={207}
              rx={29}
              ry={22}
              fill="url(#lightWarmCore)"
              opacity={isNight ? 0.58 : 0.38}
            />
          </g>
        )}

        {/* Director Office: articulated desk lamp warm pool + triple-monitor ambient bounce */}
        {sky.lampsOn && (
          <g className="anim-lamp-slow">
            <ellipse
              cx={154}
              cy={133}
              rx={38}
              ry={28}
              fill="url(#lightWarmPool)"
              opacity={isNight ? 0.44 : 0.26}
            />
            <ellipse
              cx={152}
              cy={127}
              rx={16}
              ry={13}
              fill="url(#lightWarmCore)"
              opacity={isNight ? 0.60 : 0.38}
            />
          </g>
        )}
        {sky.lampsOn && (
          <ellipse
            cx={225}
            cy={132}
            rx={62}
            ry={20}
            fill="url(#lightMonitorCyan)"
            opacity={isNight ? 0.16 : 0.08}
          />
        )}

        {/* Meeting Room: presentation screen indigo spill + cozy table overhead pool */}
        <ellipse
          cx={616}
          cy={72}
          rx={84}
          ry={24}
          fill="url(#lightMeetingIndigo)"
          opacity={meetingActive ? (isNight ? 0.36 : 0.24) : isNight ? 0.20 : 0.10}
        />
        {sky.lampsOn && (
          <g className="anim-lamp-slow">
            <ellipse
              cx={616}
              cy={173}
              rx={116}
              ry={52}
              fill="url(#lightWarmPool)"
              opacity={meetingActive ? (isNight ? 0.26 : 0.18) : isNight ? 0.11 : 0.06}
            />
          </g>
        )}

        {/* Security · SOC: subtle crimson radar & dual-station desk halos */}
        {(securityActive || sky.lampsOn) && (
          <g>
            <ellipse
              cx={994}
              cy={130}
              rx={96}
              ry={34}
              fill="url(#lightSocCrimson)"
              opacity={securityActive ? (isNight ? 0.34 : isDusk ? 0.24 : 0.14) : isNight ? 0.20 : 0.12}
            />
            <ellipse
              cx={1044}
              cy={66}
              rx={78}
              ry={22}
              fill="url(#lightSocCrimson)"
              opacity={securityActive ? (isNight ? 0.24 : isDusk ? 0.16 : 0.10) : isNight ? 0.14 : 0.08}
            />
          </g>
        )}

        {/* Accounting: iconic emerald banker's lamp pool + ledger monitor glow */}
        {sky.lampsOn ? (
          <g className="anim-lamp-slow">
            <ellipse
              cx={1276}
              cy={128}
              rx={44}
              ry={30}
              fill="url(#lightBankerGreen)"
              opacity={isNight ? 0.56 : 0.36}
            />
            <ellipse
              cx={1273}
              cy={120}
              rx={18}
              ry={14}
              fill="url(#lightBankerGreen)"
              opacity={isNight ? 0.62 : 0.40}
            />
            <ellipse
              cx={1342}
              cy={130}
              rx={36}
              ry={18}
              fill="url(#lightBankerGreen)"
              opacity={isNight ? 0.18 : 0.10}
            />
          </g>
        ) : (
          <ellipse
            cx={1274}
            cy={123}
            rx={22}
            ry={15}
            fill="url(#lightBankerGreen)"
            opacity={0.10}
          />
        )}

        {/* Development: 6 workstations (cool cyan monitor glow + warm mini-lamp contrast) */}
        {DESK_BAYS.map((bay, idx) => {
          const active = occupiedDeskIndices.has(idx);
          return (
            <g key={`desk-light-${idx}`}>
              {active && (
                <ellipse
                  cx={bay.desk.x - 4}
                  cy={bay.desk.y - 4}
                  rx={56}
                  ry={25}
                  fill="url(#lightMonitorCyan)"
                  opacity={isNight ? 0.32 : isDusk ? 0.22 : 0.13}
                />
              )}
              {active && sky.lampsOn && (
                <g className={idx % 2 === 0 ? "anim-lamp" : "anim-lamp-slow"}>
                  <ellipse
                    cx={bay.desk.x + 46}
                    cy={bay.desk.y - 4}
                    rx={30}
                    ry={22}
                    fill="url(#lightWarmPool)"
                    opacity={isNight ? 0.46 : 0.30}
                  />
                  <ellipse
                    cx={bay.desk.x + 49}
                    cy={bay.desk.y - 9}
                    rx={12}
                    ry={10}
                    fill="url(#lightWarmCore)"
                    opacity={isNight ? 0.56 : 0.36}
                  />
                </g>
              )}
              {!active && sky.lampsOn && (
                <g className={idx % 2 === 0 ? "anim-lamp-slow" : "anim-lamp"}>
                  <ellipse
                    cx={bay.desk.x + 48}
                    cy={bay.desk.y - 7}
                    rx={22}
                    ry={16}
                    fill="url(#lightWarmPool)"
                    opacity={isNight ? 0.20 : 0.12}
                  />
                  <ellipse
                    cx={bay.desk.x + 49}
                    cy={bay.desk.y - 9}
                    rx={9}
                    ry={8}
                    fill="url(#lightWarmCore)"
                    opacity={isNight ? 0.24 : 0.14}
                  />
                </g>
              )}
              {active && !sky.lampsOn && (
                <ellipse
                  cx={bay.desk.x + 49}
                  cy={bay.desk.y - 8}
                  rx={18}
                  ry={13}
                  fill="url(#lightWarmPool)"
                  opacity={0.14}
                />
              )}
            </g>
          );
        })}

        {/* Infra / DevOps Server Rack smooth vertical cyan aura */}
        {infraActive ? (
          <ellipse
            cx={626}
            cy={428}
            rx={30}
            ry={48}
            fill="url(#lightInfraCyan)"
            opacity={isNight ? 0.48 : isDusk ? 0.36 : 0.24}
          />
        ) : (
          sky.lampsOn && (
            <ellipse
              cx={626}
              cy={428}
              rx={22}
              ry={34}
              fill="url(#lightInfraCyan)"
              opacity={isNight ? 0.18 : 0.10}
            />
          )
        )}

        {/* QA & Releases: subtle cyan lab workbench & CI board halos */}
        {(qaActive || sky.lampsOn) && (
          <g>
            <ellipse
              cx={856}
              cy={440}
              rx={84}
              ry={36}
              fill="url(#lightQaCyan)"
              opacity={qaActive ? (isNight ? 0.34 : isDusk ? 0.24 : 0.14) : isNight ? 0.20 : 0.12}
            />
            <ellipse
              cx={870}
              cy={372}
              rx={64}
              ry={18}
              fill="url(#lightQaCyan)"
              opacity={qaActive ? (isNight ? 0.24 : isDusk ? 0.16 : 0.10) : isNight ? 0.14 : 0.08}
            />
          </g>
        )}

        {/* HR Room: gentle violet monitor glow at dusk / night */}
        {sky.lampsOn && (
          <ellipse
            cx={1093}
            cy={490}
            rx={50}
            ry={26}
            fill="url(#lightHrViolet)"
            opacity={isNight ? 0.22 : 0.12}
          />
        )}

        {/* Zona Café: warm overhead bistro pendant pool + espresso/pastry bar amber glow */}
        {sky.lampsOn ? (
          <g className="anim-lamp-slow">
            <ellipse
              cx={1333}
              cy={519}
              rx={86}
              ry={82}
              fill="url(#lightCafeBistro)"
              opacity={isNight ? 0.54 : 0.36}
            />
            <ellipse
              cx={1333}
              cy={512}
              rx={40}
              ry={35}
              fill="url(#lightWarmCore)"
              opacity={isNight ? 0.30 : 0.19}
            />
            <ellipse
              cx={1456}
              cy={466}
              rx={37}
              ry={64}
              fill="url(#lightCafeBistro)"
              opacity={isNight ? 0.42 : 0.26}
            />
            <ellipse
              cx={1460}
              cy={476}
              rx={19}
              ry={23}
              fill="url(#lightWarmCore)"
              opacity={isNight ? 0.26 : 0.15}
            />
          </g>
        ) : (
          <ellipse
            cx={1333}
            cy={519}
            rx={66}
            ry={60}
            fill="url(#lightCafeBistro)"
            opacity={0.09}
          />
        )}
      </g>

      {/* Scale-locked 1:1 SVG Room Title Plaques (never overlap windows or furniture on any viewport!) */}
      <g style={{ pointerEvents: "none" }} fontFamily="monospace" fontSize="9.5" fontWeight="700" letterSpacing="0.4">
        {ROOM_PLAQUE_STYLES.map(({ id, stroke, strokeOpacity, fill }) => {
          const plaque = roomPlaques[id];
          return (
            <g key={id}>
              <rect
                x={plaque.x}
                y={plaque.y}
                width={plaque.width}
                height={plaque.height}
                rx="3"
                fill="#09090b"
                fillOpacity="0.92"
                stroke={stroke}
                strokeOpacity={strokeOpacity}
                strokeWidth="1.2"
              />
              <text x={plaque.cx} y={plaque.y + 11.5} textAnchor="middle" fill={fill}>
                {plaque.label}
              </text>
            </g>
          );
        })}
      </g>
    </g>
  );
});

/**
 * Lightweight interactive SVG hitbox & hover-highlight layer kept decoupled from
 * PixelOfficeBackdrop so hovering rooms or CTA buttons NEVER re-renders the
 * full 1,500-node floorplan or glitches GPU compositing.
 */
export const OfficeRoomHotspots = memo(function OfficeRoomHotspots({
  hoveredHotspot,
  onHoverHotspot,
  onLeaveHotspot,
  onClickHotspot,
}: {
  hoveredHotspot: OfficeHotspotKind;
  onHoverHotspot: (k: Exclude<OfficeHotspotKind, null>) => void;
  onLeaveHotspot: (k: Exclude<OfficeHotspotKind, null>) => void;
  onClickHotspot: (k: Exclude<OfficeHotspotKind, null>) => void;
}) {
  const clearIf = (kind: Exclude<OfficeHotspotKind, null>) => () => {
    onLeaveHotspot(kind);
  };

  return (
    <g className="pixel-art">
      {/* Room 1 (Director): 2 distinct clickable items (Bookshelf & Kanban Whiteboard) */}
      <g
        className="cursor-pointer"
        onMouseEnter={() => onHoverHotspot("lessons")}
        onMouseLeave={clearIf("lessons")}
        onClick={() => onClickHotspot("lessons")}
      >
        <rect
          x="34"
          y="82"
          width="74"
          height="46"
          fill="transparent"
        />
        {hoveredHotspot === "lessons" && (
          <rect
            x="34"
            y="90"
            width="74"
            height="36"
            fill="#fbbf24"
            fillOpacity="0.08"
            stroke="#fbbf24"
            strokeWidth="3"
            style={{ pointerEvents: "none" }}
          />
        )}
      </g>

      <g
        className="cursor-pointer"
        onMouseEnter={() => onHoverHotspot("kanban")}
        onMouseLeave={clearIf("kanban")}
        onClick={() => onClickHotspot("kanban")}
      >
        <rect
          x="286"
          y="26"
          width="114"
          height="38"
          fill="transparent"
        />
        {hoveredHotspot === "kanban" && (
          <rect
            x="286"
            y="26"
            width="114"
            height="38"
            fill="#38bdf8"
            fillOpacity="0.08"
            stroke="#38bdf8"
            strokeWidth="3"
            style={{ pointerEvents: "none" }}
          />
        )}
      </g>

      {/* Room 2 (Meetings): entire room clickable & highlights cleanly with open doorway */}
      <g
        className="cursor-pointer"
        onMouseEnter={() => onHoverHotspot("contracts")}
        onMouseLeave={clearIf("contracts")}
        onClick={() => onClickHotspot("contracts")}
      >
        <rect
          x="430"
          y="22"
          width="372"
          height="272"
          fill="#818cf8"
          fillOpacity={hoveredHotspot === "contracts" ? 0.05 : 0}
        />
        {hoveredHotspot === "contracts" && (
          <>
            <path
              d="M 582 294 L 430 294 L 430 22 L 802 22 L 802 294 L 650 294"
              fill="none"
              stroke="#818cf8"
              strokeWidth="3.5"
              style={{ pointerEvents: "none" }}
            />
            <rect
              x="540"
              y="26"
              width="152"
              height="38"
              fill="none"
              stroke="#818cf8"
              strokeWidth="3"
              style={{ pointerEvents: "none" }}
            />
          </>
        )}
      </g>

      {/* Room 3 (Security · SOC): entire room clickable & highlights cleanly with open doorway */}
      <g
        className="cursor-pointer"
        onMouseEnter={() => onHoverHotspot("security")}
        onMouseLeave={clearIf("security")}
        onClick={() => onClickHotspot("security")}
      >
        <rect
          x="818"
          y="22"
          width="338"
          height="272"
          fill="#f43f5e"
          fillOpacity={hoveredHotspot === "security" ? 0.05 : 0}
        />
        {hoveredHotspot === "security" && (
          <>
            <path
              d="M 954 294 L 818 294 L 818 22 L 1156 22 L 1156 294 L 1022 294"
              fill="none"
              stroke="#f43f5e"
              strokeWidth="3.5"
              style={{ pointerEvents: "none" }}
            />
            <rect
              x="952"
              y="26"
              width="186"
              height="40"
              fill="none"
              stroke="#fb7185"
              strokeWidth="2.5"
              style={{ pointerEvents: "none" }}
            />
          </>
        )}
      </g>

      {/* Room 4 (Accounting): entire room clickable & highlights cleanly with open doorway */}
      <g
        className="cursor-pointer"
        onMouseEnter={() => onHoverHotspot("accounting")}
        onMouseLeave={clearIf("accounting")}
        onClick={() => onClickHotspot("accounting")}
      >
        <rect
          x="1172"
          y="22"
          width="326"
          height="272"
          fill="#34d399"
          fillOpacity={hoveredHotspot === "accounting" ? 0.05 : 0}
        />
        {hoveredHotspot === "accounting" && (
          <>
            <path
              d="M 1300 294 L 1172 294 L 1172 22 L 1498 22 L 1498 294 L 1368 294"
              fill="none"
              stroke="#34d399"
              strokeWidth="3.5"
              style={{ pointerEvents: "none" }}
            />
            <rect
              x="1318"
              y="26"
              width="166"
              height="40"
              fill="none"
              stroke="#34d399"
              strokeWidth="2.5"
              style={{ pointerEvents: "none" }}
            />
          </>
        )}
      </g>

      {/* Room 6 (QA & Releases): entire room clickable & highlights cleanly with open doorway */}
      <g
        className="cursor-pointer"
        onMouseEnter={() => onHoverHotspot("qa")}
        onMouseLeave={clearIf("qa")}
        onClick={() => onClickHotspot("qa")}
      >
        <rect
          x="672"
          y="344"
          width="282"
          height="334"
          fill="#22d3ee"
          fillOpacity={hoveredHotspot === "qa" ? 0.05 : 0}
        />
        {hoveredHotspot === "qa" && (
          <>
            <path
              d="M 702 344 L 672 344 L 672 678 L 954 678 L 954 344 L 770 344"
              fill="none"
              stroke="#22d3ee"
              strokeWidth="3.5"
              style={{ pointerEvents: "none" }}
            />
            <rect
              x="802"
              y="349"
              width="138"
              height="22"
              fill="none"
              stroke="#22d3ee"
              strokeWidth="2"
              style={{ pointerEvents: "none" }}
            />
          </>
        )}
      </g>

      {/* Room 7 (HR): entire room clickable & highlights cleanly with open doorway */}
      <g
        className="cursor-pointer"
        onMouseEnter={() => onHoverHotspot("hr")}
        onMouseLeave={clearIf("hr")}
        onClick={() => onClickHotspot("hr")}
      >
        <rect
          x="970"
          y="344"
          width="246"
          height="334"
          fill="#c084fc"
          fillOpacity={hoveredHotspot === "hr" ? 0.05 : 0}
        />
        {hoveredHotspot === "hr" && (
          <>
            <path
              d="M 1059 344 L 970 344 L 970 678 L 1216 678 L 1216 344 L 1127 344"
              fill="none"
              stroke="#c084fc"
              strokeWidth="3.5"
              style={{ pointerEvents: "none" }}
            />
            <rect
              x="1136"
              y="349"
              width="70"
              height="22"
              fill="none"
              stroke="#c084fc"
              strokeWidth="2"
              style={{ pointerEvents: "none" }}
            />
          </>
        )}
      </g>
    </g>
  );
});
