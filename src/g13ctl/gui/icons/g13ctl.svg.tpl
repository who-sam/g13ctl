<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">
  <title>G13 Studio</title>
  <desc>A Logitech G13 seen from the front: a dark body with its LCD in the main color, a grid of muted G-keys and a thumbstick with its knob in the highlight, each piece with a hard shadow.</desc>
  <defs>
    <linearGradient id="display" x1="0" y1="0" x2="1" y2="1">
      <stop stop-color="{{ icon_main }}"/>
      <stop offset="1" stop-color="{{ icon_main_end }}"/>
    </linearGradient>
  </defs>
  <g transform="translate(256 256) scale(1.2) translate(-256 -256)">
    <!-- The body; one hard shadow, as Hype's slides. -->
    <rect x="96" y="80" width="320" height="352" rx="28" fill="{{ icon_shadow }}" transform="translate(0 8)"/>
    <rect x="96" y="80" width="320" height="352" rx="28" fill="{{ icon_body }}" stroke="{{ icon_edge }}" stroke-width="3"/>
    <!-- The LCD, with a title and a meter on it as the stats screen shows. -->
    <rect x="140" y="104" width="232" height="76" rx="14" fill="url(#display)"/>
    <rect x="160" y="122" width="64" height="14" rx="7" fill="{{ icon_shadow }}" opacity=".4"/>
    <rect x="300" y="122" width="52" height="14" rx="7" fill="{{ icon_shadow }}" opacity=".4"/>
    <rect x="160" y="150" width="140" height="12" rx="6" fill="{{ icon_shadow }}" opacity=".4"/>
    <!-- M1-M3 and MR, the first one lit. -->
    <g fill="{{ icon_edge }}">
      <rect x="198" y="194" width="40" height="12" rx="6"/>
      <rect x="246" y="194" width="40" height="12" rx="6"/>
      <rect x="294" y="194" width="40" height="12" rx="6"/>
    </g>
    <rect x="150" y="194" width="40" height="12" rx="6" fill="{{ icon_mark }}"/>
    <!-- G-keys. -->
    <g fill="{{ icon_edge }}">
      <rect x="140" y="222" width="40" height="38" rx="9"/>
      <rect x="188" y="222" width="40" height="38" rx="9"/>
      <rect x="236" y="222" width="40" height="38" rx="9"/>
      <rect x="284" y="222" width="40" height="38" rx="9"/>
      <rect x="332" y="222" width="40" height="38" rx="9"/>
      <rect x="140" y="268" width="40" height="38" rx="9"/>
      <rect x="188" y="268" width="40" height="38" rx="9"/>
      <rect x="236" y="268" width="40" height="38" rx="9"/>
      <rect x="284" y="268" width="40" height="38" rx="9"/>
      <rect x="332" y="268" width="40" height="38" rx="9"/>
      <rect x="140" y="314" width="40" height="38" rx="9"/>
      <rect x="188" y="314" width="40" height="38" rx="9"/>
      <rect x="236" y="314" width="40" height="38" rx="9"/>
      <rect x="140" y="360" width="88" height="40" rx="10"/>
      <rect x="236" y="360" width="40" height="40" rx="9"/>
    </g>
    <!-- The thumbstick: its well, and the knob standing out as Omacalc's equals key. -->
    <circle cx="336" cy="370" r="38" fill="{{ icon_shadow }}" stroke="{{ icon_edge }}" stroke-width="3"/>
    <circle cx="336" cy="370" r="20" fill="{{ icon_shadow }}" transform="translate(0 6)"/>
    <circle cx="336" cy="370" r="20" fill="{{ icon_mark }}"/>
  </g>
</svg>
