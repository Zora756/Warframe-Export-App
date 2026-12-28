// Unity's Standard look, drawn on both sides. Some shoulder ribbons are single
// sheets, so the Standard shader hides them from one side.
Shader "Warframe/Double Sided"
{
    Properties
    {
        _Color ("Colour", Color) = (1,1,1,1)
        _MainTex ("Base colour", 2D) = "white" {}
        _MetallicGlossMap ("Metalness (red), smoothness (alpha)", 2D) = "black" {}
        [Normal] _BumpMap ("Normal map", 2D) = "bump" {}
        _OcclusionMap ("Occlusion", 2D) = "white" {}
        _EmissionMap ("Glow", 2D) = "black" {}
        [HDR] _EmissionColor ("Glow colour", Color) = (1,1,1,1)
    }
    SubShader
    {
        Tags { "RenderType"="Opaque" }
        Cull Off
        CGPROGRAM
        #pragma surface surf Standard fullforwardshadows addshadow
        #pragma target 3.0
        sampler2D _MainTex, _MetallicGlossMap, _BumpMap, _OcclusionMap, _EmissionMap;
        fixed4 _Color;
        half4 _EmissionColor;
        struct Input
        {
            float2 uv_MainTex;
            float facing : VFACE;
        };
        void surf (Input IN, inout SurfaceOutputStandard o)
        {
            half4 shine = tex2D(_MetallicGlossMap, IN.uv_MainTex);
            o.Albedo = tex2D(_MainTex, IN.uv_MainTex).rgb * _Color.rgb;
            o.Metallic = shine.r;
            o.Smoothness = shine.a;
            o.Normal = UnpackNormal(tex2D(_BumpMap, IN.uv_MainTex));
            o.Normal.z *= IN.facing > 0 ? 1 : -1;
            o.Occlusion = tex2D(_OcclusionMap, IN.uv_MainTex).g;
            o.Emission = tex2D(_EmissionMap, IN.uv_MainTex).rgb * _EmissionColor.rgb;
        }
        ENDCG
    }
    FallBack "Standard"
}
