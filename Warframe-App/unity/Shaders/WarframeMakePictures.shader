// Used only inside the editor, to get the game's pictures ready for Warframe/Live Layers.
Shader "Hidden/Warframe/Make Pictures"
{
    Properties { _MainTex ("", 2D) = "black" {} _Details ("", 2D) = "black" {} }
    CGINCLUDE
    #include "UnityCG.cginc"
    #pragma target 3.5
    sampler2D _MainTex, _Details;
    float4 _MainTex_TexelSize, _Mean;
    float _HasDetails, _HasShade, _HasGlow, _NoFourth;

    // Removes the stair steps from the edges of a mask but keeps them crisp.
    float4 Smooth(float2 uv)
    {
        float4 low = 1, high = 0, soft = 0;
        float total = 0;
        [loop] for (int y = -4; y <= 4; y++)
            [loop] for (int x = -4; x <= 4; x++)
            {
                float4 m = tex2Dlod(_MainTex, float4(uv + float2(x, y) * _MainTex_TexelSize.xy, 0, 0));
                float w = exp(-(x * x + y * y) / 4.5);
                soft += m * w;
                total += w;
                if (abs(x) <= 2 && abs(y) <= 2) { low = min(low, m); high = max(high, m); }
            }
        float4 place = saturate((soft / total - low) / max(high - low, 1e-3));
        return low + (high - low) * saturate((place - 0.5) * 2.2 + 0.5);
    }
    float4 Mask(v2f_img i) : SV_Target
    {
        float2 q = _MainTex_TexelSize.xy * 0.25;
        float4 m = (Smooth(i.uv + q) + Smooth(i.uv - q) + Smooth(i.uv + float2(q.x, -q.y)) + Smooth(i.uv + float2(-q.x, q.y))) / 4;
        if (_NoFourth > 0.5) m.a = 0;
        return m;
    }
    // The game's green points down. Taking the average away stops a pattern from tilting the surface.
    float4 Bump(v2f_img i) : SV_Target
    {
        float2 b = tex2D(_MainTex, i.uv).rg - _Mean.rg + 0.5;
        return float4(b.x, 1 - b.y, 0, 1);
    }
    // Glow in red, grime in green, shade in blue.
    float4 Detail(v2f_img i) : SV_Target
    {
        float3 d = tex2D(_Details, i.uv).rgb;
        return float4(tex2D(_MainTex, i.uv).r * _HasGlow, d.g * _HasDetails, lerp(1, d.b, _HasShade), 1);
    }
    float4 Copy(v2f_img i) : SV_Target { return float4(tex2D(_MainTex, i.uv).rgb, 1); }
    ENDCG
    SubShader
    {
        Cull Off ZWrite Off ZTest Always
        Pass { CGPROGRAM
            #pragma vertex vert_img
            #pragma fragment Mask
            ENDCG }
        Pass { CGPROGRAM
            #pragma vertex vert_img
            #pragma fragment Bump
            ENDCG }
        Pass { CGPROGRAM
            #pragma vertex vert_img
            #pragma fragment Detail
            ENDCG }
        Pass { CGPROGRAM
            #pragma vertex vert_img
            #pragma fragment Copy
            ENDCG }
    }
}
