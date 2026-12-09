"""
finch_intro.py - FINCH Cinematic Bird Intro & Banner Component
"""
import streamlit as st

FINCH_NAVY = "#0A1B32"
FINCH_TEAL = "#0CA69F"
FINCH_GOLD = "#ECA953"
FINCH_WHITE = "#EBFFFF"


def show_finch_intro(mode: str = "splash"):
    """
    Renders the FINCH animated bird intro in 'splash' or 'banner' mode
    using the exact #0A1B32 page background so there is no dark box seam.
    """
    is_splash = (mode == "splash")
    stage_height = 290 if is_splash else 190
    bird_scale = 1.0 if is_splash else 0.72
    title_html = (
        f"""
        <div style="text-align:center; margin-top:6px;">
            <div style="font-size:2.1rem; font-weight:800; letter-spacing:0.14em; color:{FINCH_GOLD};">
                FINCH
            </div>
            <div style="font-size:0.98rem; color:{FINCH_WHITE}; opacity:0.86; margin-top:2px;">
                Executive Financial Intelligence &amp; Fractional CFO Suite
            </div>
        </div>
        """
        if is_splash
        else ""
    )

    html_code = f"""
    <div style="
        width: 100%;
        background-color: {FINCH_NAVY};
        padding: {"18px 12px 10px 12px" if is_splash else "8px 12px 4px 12px"};
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        box-sizing: border-box;
    ">
        <div style="
            position: relative;
            width: 100%;
            max-width: 780px;
            height: {stage_height}px;
            background-color: {FINCH_NAVY};
            display: flex;
            align-items: center;
            justify-content: center;
            overflow: hidden;
        ">
            <svg viewBox="0 0 320 220" width="{int(280 * bird_scale)}" height="{int(200 * bird_scale)}"
                 style="background: {FINCH_NAVY}; overflow: visible;">
                <style>
                    @keyframes finchFlap {{
                        0%, 100% {{ transform: rotate(0deg) translateY(0px); }}
                        50% {{ transform: rotate(-14deg) translateY(-6px); }}
                    }}
                    @keyframes finchFloat {{
                        0%, 100% {{ transform: translateY(0px); }}
                        50% {{ transform: translateY(-5px); }}
                    }}
                    .finch-body-group {{
                        animation: finchFloat 2.6s ease-in-out infinite;
                        transform-origin: 155px 115px;
                    }}
                    .finch-wing {{
                        animation: finchFlap 1.15s ease-in-out infinite;
                        transform-origin: 145px 95px;
                    }}
                </style>
                <g class="finch-body-group">
                    <!-- Tail -->
                    <polygon points="118,128 84,158 106,164 134,140"
                             fill="{FINCH_TEAL}" stroke="{FINCH_WHITE}" stroke-width="2.2" stroke-linejoin="round" />
                    <!-- Lower body -->
                    <path d="M122,126 L162,88 L184,112 C180,142 152,158 122,126 Z"
                          fill="{FINCH_TEAL}" stroke="{FINCH_WHITE}" stroke-width="2.2" stroke-linejoin="round" />
                    <!-- Upper wing -->
                    <g class="finch-wing">
                        <polygon points="154,90 104,52 122,94"
                                 fill="{FINCH_TEAL}" stroke="{FINCH_WHITE}" stroke-width="2.2" stroke-linejoin="round" />
                        <polygon points="122,94 98,96 142,108"
                                 fill="{FINCH_TEAL}" stroke="{FINCH_WHITE}" stroke-width="2.2" stroke-linejoin="round" />
                    </g>
                    <!-- Head -->
                    <circle cx="176" cy="82" r="22"
                            fill="{FINCH_GOLD}" stroke="{FINCH_WHITE}" stroke-width="2" />
                    <!-- Beak -->
                    <polygon points="196,77 214,83 196,89"
                             fill="{FINCH_GOLD}" stroke="{FINCH_WHITE}" stroke-width="1.8" stroke-linejoin="round" />
                    <!-- Eye -->
                    <circle cx="184" cy="78" r="2.8" fill="{FINCH_NAVY}" />
                    <!-- Rising growth arrow -->
                    <polyline points="154,116 172,130 226,64"
                              fill="none" stroke="{FINCH_GOLD}" stroke-width="7"
                              stroke-linecap="round" stroke-linejoin="round" />
                    <polygon points="214,60 236,54 233,76"
                             fill="{FINCH_GOLD}" />
                </g>
            </svg>
        </div>
        {title_html}
    </div>
    """
    st.components.v1.html(html_code, height=stage_height + (95 if is_splash else 20), scrolling=False)