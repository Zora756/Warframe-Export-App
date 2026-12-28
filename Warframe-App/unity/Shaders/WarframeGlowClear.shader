// Energy colored pieces, whose glow breathes gently. People who block custom shaders see Standard.
Shader "Warframe/Living Glow Clear"
{
    Properties
    {
        _MainTex ("Color", 2D) = "white" {}
        _Color ("Tint", Color) = (1,1,1,1)
        [Normal] _BumpMap ("Normal", 2D) = "bump" {}
        _MetallicGlossMap ("Metal and smoothness", 2D) = "black" {}
        _OcclusionMap ("Occlusion", 2D) = "white" {}
        _EmissionMap ("Glow", 2D) = "black" {}
        _Breath ("How far the glow dims and swells", Range(0, 0.5)) = 0.25
        _Seconds ("Seconds for one breath", Float) = 4
        [Enum(UnityEngine.Rendering.CullMode)] _Cull ("Hidden side", Float) = 2
    }
    SubShader
    {
        Tags { "RenderType"="Transparent" "Queue"="Transparent" }
        Cull [_Cull]
        CGPROGRAM
        #pragma surface surf Standard alpha:fade
        #pragma target 3.0
        sampler2D _MainTex, _BumpMap, _MetallicGlossMap, _OcclusionMap, _EmissionMap;
        float4 _Color;
        float _Breath, _Seconds;

        struct Input { float2 uv_MainTex; };

        void surf (Input IN, inout SurfaceOutputStandard o)
        {
            float2 uv = IN.uv_MainTex;
            float4 colour = tex2D(_MainTex, uv) * _Color;
            float4 shine = tex2D(_MetallicGlossMap, uv);
            o.Albedo = colour.rgb;
            o.Alpha = colour.a;
            o.Normal = UnpackNormal(tex2D(_BumpMap, uv));
            o.Metallic = shine.r;
            o.Smoothness = shine.a;
            o.Occlusion = tex2D(_OcclusionMap, uv).g;
            float breath = 1 + _Breath * sin(_Time.y * 6.2832 / max(_Seconds, 0.5));
            o.Emission = tex2D(_EmissionMap, uv).rgb * breath;
        }
        ENDCG
    }
    FallBack "Standard"
}