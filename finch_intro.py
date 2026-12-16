"""
finch_intro.py - FINCH Cinematic Bird Intro & Banner Component
Pauses RAF when hidden or settled; shows static logo if already played in session.
"""

from __future__ import annotations

import streamlit as st
import streamlit.components.v1 as components

FINCH_NAVY = "#0A1B32"
FINCH_TEAL = "#0CA69F"
FINCH_GOLD = "#ECA953"
FINCH_WHITE = "#EBFFFF"


def show_finch_intro(mode: str = "splash") -> None:
    is_splash = mode == "splash"
    played_key = "_finch_splash_played"
    already_played = bool(st.session_state.get(played_key, False))
    if is_splash:
        st.session_state[played_key] = True

    stage_height = 260 if is_splash else 160
    animate_flaps = is_splash and not already_played

    title_html = (
        f"""
        <div style="text-align:center; margin-top:6px;">
            <div style="font-size:2.0rem; font-weight:800; letter-spacing:0.14em; color:{FINCH_GOLD};">
                FINCH
            </div>
            <div style="font-size:0.95rem; color:{FINCH_WHITE}; opacity:0.86; margin-top:2px;">
                Executive Financial Intelligence &amp; Fractional CFO Suite
            </div>
        </div>
        """
        if is_splash
        else ""
    )

    anim_js = (
        """
        <script>
        (function() {
            const wing = document.getElementById('finch-wing-group');
            const body = document.getElementById('finch-body-group');
            if (!wing || !body) return;
            let rafId = null;
            let running = true;
            const start = performance.now();
            const durationMs = 2400;

            function step(now) {
                if (!running) return;
                const elapsed = now - start;
                if (elapsed >= durationMs || document.hidden) {
                    wing.style.transform = 'rotate(0deg) translateY(0px)';
                    body.style.transform = 'translateY(0px)';
                    running = false;
                    rafId = null;
                    return;
                }
                const flapAngle = Math.sin(elapsed * 0.012) * -14;
                const floatY = Math.sin(elapsed * 0.005) * -4;
                wing.style.transform = `rotate(${flapAngle.toFixed(2)}deg)`;
                body.style.transform = `translateY(${floatY.toFixed(2)}px)`;
                rafId = requestAnimationFrame(step);
            }

            document.addEventListener('visibilitychange', () => {
                if (document.hidden) {
                    running = false;
                    if (rafId) cancelAnimationFrame(rafId);
                } else if ((performance.now() - start) < durationMs) {
                    running = true;
                    rafId = requestAnimationFrame(step);
                }
            });

            rafId = requestAnimationFrame(step);
        })();
        </script>
        """
        if animate_flaps
        else ""
    )

    html_code = f"""
    <div style="
        width: 100%;
        background-color: {FINCH_NAVY};
        padding: {"14px 12px 8px 12px" if is_splash else "6px 12px 4px 12px"};
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        box-sizing: border-box;
    ">
        <div style="
            position: relative;
            width: 100%;
            max-width: 760px;
            height: {stage_height}px;
            background-color: {FINCH_NAVY};
            display: flex;
            align-items: center;
            justify-content: center;
            overflow: hidden;
        ">
            <svg viewBox="0 0 320 220" width="240" height="175" style="background: {FINCH_NAVY}; overflow: visible;">
                <g id="finch-body-group" style="transform-origin: 155px 115px;">
                    <polygon points="118,128 84,158 106,164 134,140"
                             fill="{FINCH_TEAL}" stroke="{FINCH_WHITE}" stroke-width="2.2" stroke-linejoin="round" />
                    <path d="M122,126 L162,88 L184,112 C180,142 152,158 122,126 Z"
                          fill="{FINCH_TEAL}" stroke="{FINCH_WHITE}" stroke-width="2.2" stroke-linejoin="round" />
                    <g id="finch-wing-group" style="transform-origin: 145px 95px;">
                        <polygon points="154,90 104,52 122,94"
                                 fill="{FINCH_TEAL}" stroke="{FINCH_WHITE}" stroke-width="2.2" stroke-linejoin="round" />
                        <polygon points="122,94 98,96 142,108"
                                 fill="{FINCH_TEAL}" stroke="{FINCH_WHITE}" stroke-width="2.2" stroke-linejoin="round" />
                    </g>
                    <circle cx="176" cy="82" r="22" fill="{FINCH_GOLD}" stroke="{FINCH_WHITE}" stroke-width="2" />
                    <polygon points="196,77 214,83 196,89" fill="{FINCH_GOLD}" stroke="{FINCH_WHITE}" stroke-width="1.8" stroke-linejoin="round" />
                    <circle cx="184" cy="78" r="2.8" fill="{FINCH_NAVY}" />
                    <polyline points="154,116 172,130 226,64"
                              fill="none" stroke="{FINCH_GOLD}" stroke-width="7"
                              stroke-linecap="round" stroke-linejoin="round" />
                    <polygon points="214,60 236,54 233,76" fill="{FINCH_GOLD}" />
                </g>
            </svg>
        </div>
        {title_html}
    </div>
    {anim_js}
    """
    components.html(html_code, height=stage_height + (88 if is_splash else 16), scrolling=False)