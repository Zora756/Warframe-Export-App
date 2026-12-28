// Draws a warframe's materials the way the game does: a mask picks between four small
// repeating patterns (leather, porcelain, bronze...) that are laid over the model at drawing time,
// so they stay sharp up close. Colors and numbers come from the game's own material files.
// If somebody has blocked custom shaders they see the flat picture in _MainTex instead.
Shader "Warframe/Live Layers"
{
    Properties
    {
        _MainTex ("Flat picture (only for people who block shaders)", 2D) = "white" {}
        [NoScaleOffset] _Mask ("Where each layer goes", 2D) = "black" {}
        [NoScaleOffset] _Bump ("Shape bumps", 2D) = "gray" {}
        [NoScaleOffset] _Detail ("Glow, grime, occlusion", 2D) = "black" {}
        [NoScaleOffset] _TilePack ("Patterns: metal, brightness, roughness", 2DArray) = "" {}
        [NoScaleOffset] _TileBump ("Pattern bumps", 2DArray) = "" {}
        _Layer0 ("Layer 1: pattern, bumps, strength, grime roughness", Vector) = (0,0,0,0)
        _Layer1 ("Layer 2", Vector) = (0,0,0,0)
        _Layer2 ("Layer 3", Vector) = (0,0,0,0)
        _Layer3 ("Layer 4", Vector) = (0,0,0,0)
        _Scales01 ("Repeats of layers 1 and 2", Vector) = (1,1,1,1)
        _Scales23 ("Repeats of layers 3 and 4", Vector) = (1,1,1,1)
        _Tint0 ("Tint 1", Vector) = (1,1,1,1)
        _Tint1 ("Tint 2", Vector) = (1,1,1,1)
        _Tint2 ("Tint 3", Vector) = (1,1,1,1)
        _Tint3 ("Tint 4", Vector) = (1,1,1,1)
        _Dirt0 ("Grime 1", Vector) = (0,0,0,0)
        _Dirt1 ("Grime 2", Vector) = (0,0,0,0)
        _Dirt2 ("Grime 3", Vector) = (0,0,0,0)
        _Dirt3 ("Grime 4", Vector) = (0,0,0,0)
        _Base ("Untinted color (rgb)", Vector) = (1,1,1,1)
        _BaseShine ("Untinted metal, roughness", Vector) = (0,0.5,0,0)
        _GlowLow ("Glow, dim", Vector) = (0,0,0,0)
        _GlowHigh ("Glow, bright", Vector) = (0,0,0,0)
        [NoScaleOffset] _Shine ("Metal (red), roughness (blue), for materials that keep them in one picture", 2D) = "black" {}
        [Toggle] _UseShine ("Use that picture", Float) = 0
        [Toggle(_NEBULA)] _Nebula ("Fill the chosen layers with a nebula", Float) = 0
        _NebulaOn ("Which layers are filled", Vector) = (0,0,0,0)
        [NoScaleOffset] _NebulaMap ("Clouds (red), stars (green)", 2D) = "black" {}
        _Bright ("First energy color", Vector) = (1,1,1,1)
        _Deep ("Second energy color", Vector) = (1,1,1,1)
        _Numbers ("Strength, cloud repeats, star repeats, depth", Vector) = (1,4,5.5,0.02)
        _More ("Drift sideways, drift up, unused, star brightness", Vector) = (0.009,0.01,3,65)
        _Gain ("Brightness of the nebula", Range(0,3)) = 1
        _Speed ("Speed of the drift", Range(0,5)) = 1
        [Enum(UnityEngine.Rendering.CullMode)] _Cull ("Hidden side", Float) = 2
    }
    SubShader
    {
        Tags { "RenderType"="Opaque" }
        Cull [_Cull]
        CGPROGRAM
        #pragma surface surf Standard fullforwardshadows addshadow
        #pragma target 3.5
        #pragma require 2darray
        #pragma shader_feature_local _NEBULA
        sampler2D _MainTex, _Mask, _Bump, _Detail, _Shine;
        float4 _Mask_TexelSize;
        UNITY_DECLARE_TEX2DARRAY(_TilePack);
        UNITY_DECLARE_TEX2DARRAY(_TileBump);
        float4 _Layer0, _Layer1, _Layer2, _Layer3, _Scales01, _Scales23;
        float4 _Tint0, _Tint1, _Tint2, _Tint3, _Dirt0, _Dirt1, _Dirt2, _Dirt3;
        float4 _Base, _BaseShine, _GlowLow, _GlowHigh;
        float _UseShine;
        sampler2D _NebulaMap;
        float4 _NebulaOn, _Bright, _Deep, _Numbers, _More;
        float _Gain, _Speed;
        struct Input { float2 uv_MainTex; float3 viewDir; float facing : VFACE; };

        // Reads the mask with a smooth curve between its pixels, so that no squares show
        // up close, and tightens the edges that are hard in the game. Soft fades stay soft.
        float4 SmoothMask(float2 uv)
        {
            float2 dx = ddx(uv), dy = ddy(uv);
            float2 at = uv * _Mask_TexelSize.zw - 0.5;
            float2 f = frac(at), whole = at - f;
            float2 w0 = (1 - f) * (1 - f) * (1 - f) / 6;
            float2 w1 = (4 - 6 * f * f + 3 * f * f * f) / 6;
            float2 w3 = f * f * f / 6;
            float2 w2 = 1 - w0 - w1 - w3;
            float2 g0 = w0 + w1, g1 = w2 + w3;
            float2 a = (whole - 0.5 + w1 / g0) * _Mask_TexelSize.xy;
            float2 b = (whole + 1.5 + w3 / g1) * _Mask_TexelSize.xy;
            float4 m = (tex2Dgrad(_Mask, a, dx, dy) * g0.x + tex2Dgrad(_Mask, float2(b.x, a.y), dx, dy) * g1.x) * g0.y
                     + (tex2Dgrad(_Mask, float2(a.x, b.y), dx, dy) * g0.x + tex2Dgrad(_Mask, b, dx, dy) * g1.x) * g1.y;
            float pixel = max(length(dx), length(dy)) * _Mask_TexelSize.z; // mask pixels per screen pixel
            float4 slope = sqrt(ddx(m) * ddx(m) + ddy(m) * ddy(m)) / max(pixel, 1e-4);
            float4 hard = smoothstep(0.08, 0.22, slope) * saturate(2 - 2 * pixel);
            return lerp(m, saturate((m - 0.5) * 2.5 + 0.5), hard);
        }

        void Lay(float2 uv, float2 scale, float4 layer, float4 tint, float4 dirt, float on, float grime,
                 inout float3 colour, inout float bright, inout float metal, inout float rough, inout float2 bumps)
        {
            float2 at = uv * scale;
            float3 pack = UNITY_SAMPLE_TEX2DARRAY(_TilePack, float3(at, max(layer.x, 0))).rgb;
            pack = layer.x < 0 ? float3(metal, 0.5, rough) : pack; // no pattern of its own
            float2 bump = (UNITY_SAMPLE_TEX2DARRAY(_TileBump, float3(at, layer.y)).rg - 0.5) * 2 * layer.z;
            float amount = grime * dirt.a;
            colour = lerp(colour, lerp(tint.rgb, dirt.rgb, amount), on);
            metal = lerp(metal, pack.r, on);
            bright = lerp(bright, pack.g, on);
            rough = lerp(rough, lerp(pack.b, layer.w, amount), on);
            bumps = lerp(bumps, bump, on);
        }

        // The nebula, worked out as in Warframe/Nebula. A sheet: repeats, depth, drift and where it starts.
        float2 Sheet(float2 uv, float2 slide, float repeats, float4 s)
        {
            float2 drift = frac(_Time.y * _Speed * _More.xy * s.z);
            return tex2D(_NebulaMap, (uv + slide * s.y) * repeats * s.x + s.w + drift).rg;
        }

        float3 Nebula(float2 uv, float3 normal, float3 eye)
        {
            eye = normalize(eye);
            eye.z = abs(eye.z);
            float2 slide = (-eye.xy / max(eye.z, 0.35) - normal.xy * 0.25) * _Numbers.w;
            float clouds = saturate(Sheet(uv, slide, _Numbers.y, float4(1, 1, 1, 0)).r * 0.6
                                  + Sheet(uv, slide, _Numbers.y, float4(0.6, 3, -0.6, 0.37)).r * 0.6);
            float stars = pow(Sheet(uv, slide, _Numbers.z, float4(1, 0.5, 1, 0)).g, 1.5)
                        + pow(Sheet(uv, slide, _Numbers.z, float4(0.7, 2, 0.6, 0.53)).g, 1.5) * 0.8
                        + pow(Sheet(uv, slide, _Numbers.z, float4(1.6, 3.5, 0.3, 0.21)).g, 1.5) * 0.6;
            float facing = saturate(dot(normal, eye));
            return (lerp(_Deep.rgb, _Bright.rgb, clouds) * pow(clouds, 1.5) * 1.25
                 + min(_Bright.rgb * stars * _More.w * 0.2, 4)) * facing * facing * _Numbers.x * _Gain;
        }

        void surf (Input IN, inout SurfaceOutputStandard o)
        {
            float2 uv = IN.uv_MainTex;
            float4 mask = SmoothMask(uv);
            float3 detail = tex2D(_Detail, uv).rgb;
            float3 colour = _Base.rgb;
            float bright = 0.5, metal = _BaseShine.x, rough = _BaseShine.y;
            float2 bumps = 0;
            Lay(uv, _Scales01.xy, _Layer0, _Tint0, _Dirt0, mask.r, detail.g, colour, bright, metal, rough, bumps);
            Lay(uv, _Scales01.zw, _Layer1, _Tint1, _Dirt1, mask.g, detail.g, colour, bright, metal, rough, bumps);
            Lay(uv, _Scales23.xy, _Layer2, _Tint2, _Dirt2, mask.b, detail.g, colour, bright, metal, rough, bumps);
            Lay(uv, _Scales23.zw, _Layer3, _Tint3, _Dirt3, mask.a, detail.g, colour, bright, metal, rough, bumps);

            float3 shine = tex2D(_Shine, uv).rgb;
            metal = lerp(metal, shine.r, _UseShine);
            rough = lerp(rough, shine.b, _UseShine);

            float2 xy = tex2D(_Bump, uv).rg * 2 - 1 + bumps;
            xy /= max(1, length(xy) / 0.98);
            float3 normal = float3(xy, sqrt(1 - dot(xy, xy)));
            #ifdef _NEBULA
            // Clear black glass in place of the layer's own color; its pattern still shades the light inside.
            float filled = 0;
            filled = lerp(filled, _NebulaOn.x, mask.r);
            filled = lerp(filled, _NebulaOn.y, mask.g);
            filled = lerp(filled, _NebulaOn.z, mask.b);
            filled = lerp(filled, _NebulaOn.w, mask.a);
            colour *= 1 - 0.95 * filled;
            metal *= 1 - filled;
            rough = lerp(rough, 0.08 + 0.25 * rough, filled);
            #endif
            // Fine bumps glitter when they are smaller than a pixel; dull them there instead.
            float3 nx = ddx(normal), ny = ddy(normal);
            float spread = min(0.5 * (dot(nx, nx) + dot(ny, ny)), 0.18);
            float square = rough * rough;
            rough = sqrt(sqrt(saturate(square * square + spread)));

            o.Albedo = saturate(colour * bright * 2);
            normal.z *= IN.facing > 0 ? 1 : -1;
            o.Normal = normal;
            o.Metallic = metal;
            o.Smoothness = 1 - rough;
            o.Occlusion = detail.b;
            o.Emission = lerp(_GlowLow.rgb, _GlowHigh.rgb, detail.r) * detail.r;
            #ifdef _NEBULA
            o.Emission += Nebula(uv, float3(normal.xy, abs(normal.z)), IN.viewDir) * min(bright * 2, 1.5) * filled;
            #endif
        }
        ENDCG
    }
    FallBack "Standard"
}
