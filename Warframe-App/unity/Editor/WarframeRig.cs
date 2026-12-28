// The body skeleton every warframe shares, and how Unity is told that it is a person.
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

public static class WarframeRig
{
    public static Dictionary<string, string> BoneMap()
    {
        var map = new Dictionary<string, string>
        {
            { "Hips", "GAME_C1_HIP1" }, { "Spine", "GAME_C1_SPINE2" }, { "Chest", "GAME_C1_SPINE5" },
            { "Neck", "GAME_C1_NECK1" }, { "Head", "GAME_C1_HEAD1" },
        };
        foreach (var side in new[] { ("Left", "GAME_L1_"), ("Right", "GAME_R1_") })
        {
            string human = side.Item1, bone = side.Item2;
            map[human + "Shoulder"] = bone + "CLAV1";
            map[human + "UpperArm"] = bone + "ARM1";
            map[human + "LowerArm"] = bone + "ARM2";
            map[human + "Hand"] = bone + "ARM3";
            map[human + "UpperLeg"] = bone + "LEG1";
            map[human + "LowerLeg"] = bone + "LEG2";
            map[human + "Foot"] = bone + "LEG3";
            map[human + "Toes"] = bone + "LEG4";
            string[] fingers = { "Index", "Middle", "Ring", "Little", "Thumb" };
            string[] joints = { "Proximal", "Intermediate", "Distal" };
            for (int f = 0; f < 5; f++)
                for (int j = 0; j < 3; j++)
                    map[human + " " + fingers[f] + " " + joints[j]] = bone + "FINGER" + (f * 3 + j + 1);
        }
        return map;
    }

    public static HumanDescription Describe(GameObject model, Dictionary<string, string> map)
    {
        return new HumanDescription
        {
            human = map.Select(p => new HumanBone
            {
                humanName = p.Key, boneName = p.Value, limit = new HumanLimit { useDefaultValues = true },
            }).ToArray(),
            skeleton = model.GetComponentsInChildren<Transform>(true).Select(t => new SkeletonBone
            {
                name = t.name, position = t.localPosition, rotation = t.localRotation, scale = t.localScale,
            }).ToArray(),
            upperArmTwist = 0.5f, lowerArmTwist = 0.5f, upperLegTwist = 0.5f, lowerLegTwist = 0.5f,
            armStretch = 0.05f, legStretch = 0.05f, feetSpacing = 0, hasTranslationDoF = false,
        };
    }

    static void Aim(Transform bone, Vector3 target, Vector3 direction)
    {
        bone.rotation = Quaternion.FromToRotation(target - bone.position, direction) * bone.rotation;
    }

    public static void StandInTPose(Dictionary<string, Transform> bones)
    {
        foreach (string s in new[] { "GAME_L1_", "GAME_R1_" })
        {
            Transform hand = bones[s + "ARM3"];
            var outward = hand.position.x > 0 ? Vector3.right : Vector3.left;
            Aim(bones[s + "ARM1"], bones[s + "ARM2"].position, outward);
            Aim(bones[s + "ARM2"], hand.position, outward);
            Aim(hand, (bones[s + "FINGER4"].position + bones[s + "FINGER7"].position) / 2, outward);

            // Turn the palm down: the index knuckle goes in front of the little one.
            var knuckles = bones[s + "FINGER1"].position - bones[s + "FINGER10"].position;
            knuckles.x = 0;
            float roll = Vector3.SignedAngle(knuckles, Vector3.forward, outward);
            hand.rotation = Quaternion.AngleAxis(roll, outward) * hand.rotation;

            for (int first = 1; first <= 10; first += 3)
                for (int j = first; j < first + 2; j++)
                    Aim(bones[s + "FINGER" + j], bones[s + "FINGER" + (j + 1)].position, outward);

            Transform foot = bones[s + "LEG3"];
            var footTurn = foot.rotation;
            Aim(bones[s + "LEG1"], bones[s + "LEG2"].position, Vector3.down);
            Aim(bones[s + "LEG2"], foot.position, Vector3.down);
            foot.rotation = footTurn;
        }
    }
}
