// Skin like glass with a nebula inside. The game's own picture of clouds (red) and stars (green)
// is read several times, each time as if it lay deeper under the surface, so the sheets slide
// against each other when you move. They also drift slowly by themselves.
// The numbers beside each sheet are the same as in nebula.py and the color picker.
// If somebody has blocked custom shaders they see the still nebula in _EmissionMap instead.
Shader "Warframe/Nebula"
{
    Properties
    {
        _MainTex ("Color", 2D) = "white" {}
        [NoScaleOffset] _MetallicGlossMap ("Metal (red), smoothness (alpha)", 2D) = "black" {}
        [NoScaleOffset] _BumpMap ("Shape bumps", 2D) = "bump" {}
        [NoScaleOffset] _EmissionMap ("Glow, with a still nebula", 2D) = "black" {}
        [NoScaleOffset] _Nebula ("Nebula where red, shade in green, drawn lines in blue", 2D) = "black" {}
        [NoScaleOffset] _NebulaMap ("Clouds (red), stars (green)", 2D) = "black" {}
        _Bright ("First energy color", Vector) = (1,1,1,1)
        _Deep ("Second energy color", Vector) = (1,1,1,1)
        _Numbers ("Strength, cloud repeats, star repeats, depth", Vector) = (1,4,5.5,0.02)
        _More ("Drift sideways, drift up, unused, star brightness", Vector) = (0.009,0.01,3,65)
        _Gain ("Brightness of the nebula", Range(0,3)) = 1
        _Speed ("Speed of the drift", Range(0,5)) = 1
        _Start ("Where the drift starts, in seconds", Float) = 0
        [Enum(UnityEngine.Rendering.CullMode)] _Cull ("Hidden side", Float) = 2
    }
    SubShader
    {
        Tags { "RenderType"="Opaque" }
        Cull [_Cull]
        CGPROGRAM
        #pragma surface surf Standard fullforwardshadows addshadow
        #pragma target 3.5
        sampler2D _MainTex, _MetallicGlossMap, _BumpMap, _EmissionMap, _Nebula, _NebulaMap;
        float4 _Bright, _Deep, _Numbers, _More;
        float _Gain, _Speed, _Start;

        struct Input { float2 uv_MainTex; float3 viewDir; float facing : VFACE; };

        // One sheet: repeats, depth, drift (each times the game's number) and where it starts.
        float2 Sheet(float2 uv, float2 slide, float repeats, float4 s)
        {
            float2 drift = frac((_Time.y * _Speed + _Start) * _More.xy * s.z);
            return tex2D(_NebulaMap, (uv + slide * s.y) * repeats * s.x + s.w + drift).rg;
        }

        void surf (Input IN, inout SurfaceOutputStandard o)
        {
            float2 uv = IN.uv_MainTex;
            float4 shine = tex2D(_MetallicGlossMap, uv);
            float3 where = tex2D(_Nebula, uv).rgb;
            float3 normal = UnpackNormal(tex2D(_BumpMap, uv));
            float3 eye = normalize(IN.viewDir);
            eye.z = abs(eye.z);

            // Bending a little with the bumps makes the surface read as glass.
            float2 slide = (-eye.xy / max(eye.z, 0.35) - normal.xy * 0.25) * _Numbers.w;
            float clouds = saturate(Sheet(uv, slide, _Numbers.y, float4(1, 1, 1, 0)).r * 0.6
                                  + Sheet(uv, slide, _Numbers.y, float4(0.6, 3, -0.6, 0.37)).r * 0.6);
            float stars = pow(Sheet(uv, slide, _Numbers.z, float4(1, 0.5, 1, 0)).g, 1.5)
                        + pow(Sheet(uv, slide, _Numbers.z, float4(0.7, 2, 0.6, 0.53)).g, 1.5) * 0.8
                        + pow(Sheet(uv, slide, _Numbers.z, float4(1.6, 3.5, 0.3, 0.21)).g, 1.5) * 0.6;
            float3 light = lerp(_Deep.rgb, _Bright.rgb, clouds) * pow(clouds, 1.5) * 1.25
                         + min(_Bright.rgb * stars * _More.w * 0.2, 4);
            // It darkens toward the outline, as in the game.
            float facing = saturate(dot(normal, eye));
            light *= facing * facing * where.b * 1.5 * _Numbers.x * _Gain;

            o.Albedo = tex2D(_MainTex, uv).rgb;
            o.Metallic = shine.r;
            o.Smoothness = shine.a;
            o.Occlusion = where.g;
            normal.z *= IN.facing > 0 ? 1 : -1;
            o.Normal = normal;
            o.Emission = lerp(tex2D(_EmissionMap, uv).rgb, light, where.r);
        }
        ENDCG
    }
    FallBack "Standard"
}
