const { createApp, ref, reactive, watch, onMounted, onBeforeUnmount, computed } = Vue;
const isReferenceUrl = (url) => /^https?:\/\//i.test(String(url || ''));

const rawFetch = window.fetch.bind(window);
window.fetch = async (...args) => {
    const res = await rawFetch(...args);
    if (res.status === 401 && window.location.pathname !== '/login') {
        window.location.href = '/login';
    }
    return res;
};

// 静态视频模型能力表（与 fish2api 的 core/fish_video_specs.py 全部 25 个可用视频模型对齐）
const VIDEO_MODEL_CAPS = {
    "kling-4-5": {
        "description": "Up to 45 s videos from text or start and end frames, in 1080p.",
        "promptPolicy": "required",
        "promptMaxChars": 22000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "1:1",
            "4:3",
            "3:4",
            "21:9"
        ],
        "resolutions": [
            "480p",
            "1080p"
        ],
        "durations": [
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
            25,
            26,
            27,
            28,
            29,
            30,
            31,
            32,
            33,
            34,
            35,
            36,
            37,
            38,
            39,
            40,
            41,
            42,
            43,
            44,
            45
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "1080p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 0,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 2,
        "variants": [
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": 2,
                "roleLimits": {},
                "paramOptions": {
                    "ratio": []
                }
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {}
    },
    "kling-4-0": {
        "description": "Steadier big motion and camera moves, up to 30 s with auto multi-shot, in 4K.",
        "promptPolicy": "required",
        "promptMaxChars": 11000,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "1:1",
            "21:9"
        ],
        "resolutions": [
            "720p",
            "1080p",
            "2k",
            "4k"
        ],
        "durations": [
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
            25,
            26,
            27,
            28,
            29,
            30
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 10,
            "videoRef": 5,
            "audioRef": 0,
            "sourceVideo": 1,
            "sourceAudio": 0
        },
        "maxRefs": 15,
        "variants": [
            {
                "key": "edit",
                "required": [
                    "sourceVideo"
                ],
                "roles": [
                    "sourceVideo",
                    "ref"
                ],
                "maxRefs": 11,
                "roleLimits": {
                    "sourceVideo": 1,
                    "ref": 10
                },
                "paramOptions": {
                    "ratio": []
                }
            },
            {
                "key": "reference_video_start",
                "required": [
                    "videoRef",
                    "startFrame"
                ],
                "roles": [
                    "videoRef",
                    "startFrame",
                    "ref"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "videoRef": 5,
                    "startFrame": 1,
                    "ref": 9
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "ref"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "videoRef": 5,
                    "ref": 10
                },
                "paramOptions": {}
            },
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "startFrame"
                ],
                "maxRefs": 10,
                "roleLimits": {
                    "ref": 10,
                    "startFrame": 1
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": 2,
                "roleLimits": {},
                "paramOptions": {
                    "ratio": []
                }
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 3.0,
                "maxSec": 30.0,
                "maxTotalSec": 30.0
            },
            "sourceVideo": {
                "minSec": 3.0,
                "maxSec": 30.0,
                "maxTotalSec": null
            }
        }
    },
    "kling-o3-pro": {
        "description": "Up to 7 reference images keep characters and scenes consistent for unlimited creative possibilities.",
        "promptPolicy": "required",
        "promptMaxChars": 2500,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "1:1"
        ],
        "resolutions": [],
        "durations": [
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "",
            "duration": 3,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 7,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 7,
        "variants": [
            {
                "key": "reference_start",
                "required": [
                    "ref",
                    "startFrame"
                ],
                "roles": [
                    "ref",
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": 7,
                "roleLimits": {
                    "ref": 7
                },
                "paramOptions": {}
            },
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref"
                ],
                "maxRefs": 7,
                "roleLimits": {
                    "ref": 7
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": 2,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {}
    },
    "kling-3-pro": {
        "description": "Higher-end motion and camera control for premium short clips.",
        "promptPolicy": "optional",
        "promptMaxChars": 2500,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": true,
        "ratios": [
            "16:9",
            "9:16",
            "1:1"
        ],
        "resolutions": [],
        "durations": [
            5,
            10
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 0,
            "ref": 0,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": null,
        "variants": [
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {}
    },
    "kling-2-6-pro": {
        "description": "Reliable cinematic clips from text or a start frame.",
        "promptPolicy": "required",
        "promptMaxChars": 2500,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": true,
        "ratios": [
            "16:9",
            "9:16",
            "1:1"
        ],
        "resolutions": [],
        "durations": [
            5,
            10
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 0,
            "ref": 0,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": null,
        "variants": [
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {}
    },
    "minimax-h3-max": {
        "description": "Prompt-faithful Max with mixed image, video and audio references; reference mode supports up to 768P.",
        "promptPolicy": "required",
        "promptMaxChars": 50000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "21:9",
            "16:9",
            "4:3",
            "1:1",
            "3:4",
            "9:16"
        ],
        "resolutions": [
            "480P",
            "768P",
            "1080P"
        ],
        "durations": [
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "768P",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 9,
            "videoRef": 3,
            "audioRef": 3,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 12,
        "variants": [
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 12,
                "roleLimits": {
                    "ref": 9,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {
                    "resolution": [
                        "480P",
                        "768P"
                    ]
                }
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 6,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {
                    "resolution": [
                        "480P",
                        "768P"
                    ]
                }
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            }
        }
    },
    "minimax-h3-max-turbo": {
        "description": "Faster text-to-video and start/end-frame generation at half the Max price for the same settings. No mixed references.",
        "promptPolicy": "required",
        "promptMaxChars": 50000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "21:9",
            "16:9",
            "4:3",
            "1:1",
            "3:4",
            "9:16"
        ],
        "resolutions": [
            "480P",
            "768P",
            "1080P"
        ],
        "durations": [
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "768P",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 0,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": null,
        "variants": [
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            }
        }
    },
    "minimax-h3": {
        "description": "Mixed image, video and audio references keep characters and voices consistent.",
        "promptPolicy": "required",
        "promptMaxChars": 7000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "21:9",
            "16:9",
            "4:3",
            "1:1",
            "3:4",
            "9:16"
        ],
        "resolutions": [
            "768P",
            "2K"
        ],
        "durations": [
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "768P",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 9,
            "videoRef": 3,
            "audioRef": 3,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 12,
        "variants": [
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 12,
                "roleLimits": {
                    "ref": 9,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": null,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            }
        }
    },
    "minimax-sol-h3": {
        "description": "The fast H3: quick, low-cost clips for trying ideas.",
        "promptPolicy": "required",
        "promptMaxChars": 12000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "4:3",
            "1:1",
            "3:4",
            "9:16"
        ],
        "resolutions": [
            "480P",
            "720P",
            "1080P"
        ],
        "durations": [
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720P",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 9,
            "videoRef": 3,
            "audioRef": 3,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 12,
        "variants": [
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 12,
                "roleLimits": {
                    "ref": 9,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 6,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "keyframes_audio",
                "required": [
                    "startFrame",
                    "endFrame",
                    "audioRef"
                ],
                "roles": [
                    "startFrame",
                    "endFrame",
                    "audioRef"
                ],
                "maxRefs": 3,
                "roleLimits": {
                    "startFrame": 1,
                    "endFrame": 1,
                    "audioRef": 1
                },
                "paramOptions": {
                    "ratio": [],
                    "resolution": [
                        "720P",
                        "1080P"
                    ],
                    "duration": []
                }
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame"
                ],
                "maxRefs": 1,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            }
        }
    },
    "minimax-h3-max-recast": {
        "description": "Replace the people in a video with 1–4 photos. Keeps the motion, camera and sound.",
        "promptPolicy": "optional",
        "promptMaxChars": 2000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [],
        "resolutions": [
            "768P",
            "1080P"
        ],
        "durations": [],
        "counts": [
            1,
            2,
            3,
            4
        ],
        "defaults": {
            "ratio": "",
            "resolution": "768P",
            "duration": null,
            "count": 1
        },
        "roleMax": {
            "startFrame": 0,
            "endFrame": 0,
            "ref": 4,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 1,
            "sourceAudio": 0
        },
        "maxRefs": 5,
        "variants": [
            {
                "key": "edit",
                "required": [
                    "sourceVideo",
                    "ref"
                ],
                "roles": [
                    "sourceVideo",
                    "ref"
                ],
                "maxRefs": 5,
                "roleLimits": {
                    "sourceVideo": 1,
                    "ref": 4
                },
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "sourceVideo": {
                "minSec": 5.0,
                "maxSec": 30.0,
                "maxTotalSec": null
            }
        }
    },
    "seedance-2.5": {
        "description": "Latest Seedance generation with mixed media references, native audio and clips up to 30s.",
        "promptPolicy": "required",
        "promptMaxChars": 20000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "4:3",
            "3:4",
            "1:1",
            "21:9",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "720p",
            "1080p"
        ],
        "durations": [
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
            25,
            26,
            27,
            28,
            29,
            30
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "480p",
            "duration": 4,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 30,
            "videoRef": 10,
            "audioRef": 10,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 50,
        "variants": [
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 50,
                "roleLimits": {
                    "ref": 30,
                    "videoRef": 10,
                    "audioRef": 10
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": null,
                "roleLimits": {
                    "videoRef": 10,
                    "audioRef": 10
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {
                    "ratio": [
                        "adaptive"
                    ]
                }
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 1.8,
                "maxSec": 30.2,
                "maxTotalSec": 30.2
            },
            "audioRef": {
                "minSec": 1.8,
                "maxSec": 30.2,
                "maxTotalSec": 30.2
            }
        }
    },
    "seedance-2.0": {
        "description": "Flexible ByteDance video with start/end frames and media references.",
        "promptPolicy": "required",
        "promptMaxChars": 20000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "4:3",
            "3:4",
            "1:1",
            "21:9",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "720p",
            "1080p"
        ],
        "durations": [
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "480p",
            "duration": 4,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 9,
            "videoRef": 3,
            "audioRef": 3,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 15,
        "variants": [
            {
                "key": "i2v_start_end_ref",
                "required": [
                    "startFrame",
                    "endFrame",
                    "ref"
                ],
                "roles": [
                    "startFrame",
                    "endFrame",
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "ref": 7,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v_start_ref",
                "required": [
                    "startFrame",
                    "ref"
                ],
                "roles": [
                    "startFrame",
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "ref": 8,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v_start_end",
                "required": [
                    "startFrame",
                    "endFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v_ref",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "ref": 9,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "t2v_video_ref",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": null,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            }
        }
    },
    "seedance-2.0-fast": {
        "description": "Faster Seedance 2.0 runs for quick drafts at 480p/720p.",
        "promptPolicy": "required",
        "promptMaxChars": 20000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "4:3",
            "3:4",
            "1:1",
            "21:9",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "720p"
        ],
        "durations": [
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "480p",
            "duration": 4,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 0,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": null,
        "variants": [
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {}
    },
    "seedance-2.0-mini": {
        "description": "Smallest, most affordable Seedance 2.0 tier at 480p/720p.",
        "promptPolicy": "required",
        "promptMaxChars": 20000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "4:3",
            "3:4",
            "1:1",
            "21:9",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "720p"
        ],
        "durations": [
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "480p",
            "duration": 4,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 9,
            "videoRef": 3,
            "audioRef": 3,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 15,
        "variants": [
            {
                "key": "i2v_start_end_ref",
                "required": [
                    "startFrame",
                    "endFrame",
                    "ref"
                ],
                "roles": [
                    "startFrame",
                    "endFrame",
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "ref": 7,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v_start_ref",
                "required": [
                    "startFrame",
                    "ref"
                ],
                "roles": [
                    "startFrame",
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "ref": 8,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v_start_end",
                "required": [
                    "startFrame",
                    "endFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v_ref",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "ref": 9,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "t2v_video_ref",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": null,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 15.2,
                "maxTotalSec": 15.2
            }
        }
    },
    "seedance-1-5-pro": {
        "description": "Fast, budget-friendly ByteDance video at 480p/720p.",
        "promptPolicy": "required",
        "promptMaxChars": 20000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "4:3",
            "3:4",
            "1:1",
            "21:9",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "720p"
        ],
        "durations": [
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "480p",
            "duration": 4,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 0,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": null,
        "variants": [
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {}
    },
    "wan-3-0": {
        "description": "Generate 2–30 second videos from text, frames, or media references.",
        "promptPolicy": "required",
        "promptMaxChars": 5000,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "4:3",
            "1:1",
            "3:4",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "720p",
            "1080p"
        ],
        "durations": [
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
            25,
            26,
            27,
            28,
            29,
            30
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 10,
            "videoRef": 5,
            "audioRef": 5,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 16,
        "variants": [
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 16,
                "roleLimits": {
                    "ref": 10,
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 10,
                "roleLimits": {
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "reference_audio",
                "required": [
                    "audioRef"
                ],
                "roles": [
                    "audioRef"
                ],
                "maxRefs": 5,
                "roleLimits": {
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 0.0,
                "maxSec": 15.0,
                "maxTotalSec": 15.0
            },
            "audioRef": {
                "minSec": 0.0,
                "maxSec": 15.0,
                "maxTotalSec": 15.0
            }
        }
    },
    "wan-3-0-prime": {
        "description": "Higher-fidelity WAN 3.0 for 2–30 second videos from text, frames, or media references.",
        "promptPolicy": "required",
        "promptMaxChars": 5000,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "4:3",
            "1:1",
            "3:4",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "720p",
            "1080p"
        ],
        "durations": [
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
            25,
            26,
            27,
            28,
            29,
            30
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 10,
            "videoRef": 5,
            "audioRef": 5,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 16,
        "variants": [
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 16,
                "roleLimits": {
                    "ref": 10,
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 10,
                "roleLimits": {
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "reference_audio",
                "required": [
                    "audioRef"
                ],
                "roles": [
                    "audioRef"
                ],
                "maxRefs": 5,
                "roleLimits": {
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 0.0,
                "maxSec": 15.0,
                "maxTotalSec": 15.0
            },
            "audioRef": {
                "minSec": 0.0,
                "maxSec": 15.0,
                "maxTotalSec": 15.0
            }
        }
    },
    "happy-wan": {
        "description": "Generate or edit 2–45 second videos from text, frames, or media references.",
        "promptPolicy": "required",
        "promptMaxChars": 20000,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": false,
        "ratios": [
            "21:9",
            "16:9",
            "9:16",
            "4:3",
            "1:1",
            "3:4",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "720p",
            "1080p"
        ],
        "durations": [
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
            25,
            26,
            27,
            28,
            29,
            30,
            31,
            32,
            33,
            34,
            35,
            36,
            37,
            38,
            39,
            40,
            41,
            42,
            43,
            44,
            45
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 10,
            "videoRef": 5,
            "audioRef": 5,
            "sourceVideo": 1,
            "sourceAudio": 0
        },
        "maxRefs": 16,
        "variants": [
            {
                "key": "edit",
                "required": [
                    "sourceVideo"
                ],
                "roles": [
                    "sourceVideo",
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 16,
                "roleLimits": {
                    "sourceVideo": 1,
                    "ref": 10,
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {
                    "ratio": [],
                    "duration": []
                }
            },
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 16,
                "roleLimits": {
                    "ref": 10,
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 10,
                "roleLimits": {
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "reference_audio",
                "required": [
                    "audioRef"
                ],
                "roles": [
                    "audioRef"
                ],
                "maxRefs": 5,
                "roleLimits": {
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 45.0,
                "maxTotalSec": 45.0
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 45.0,
                "maxTotalSec": 45.0
            },
            "sourceVideo": {
                "minSec": 2.0,
                "maxSec": 45.0,
                "maxTotalSec": null
            }
        }
    },
    "happy-wan-prime": {
        "description": "Higher-fidelity HappyWan: generate or edit 2–45 second videos with richer detail.",
        "promptPolicy": "required",
        "promptMaxChars": 20000,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": false,
        "ratios": [
            "21:9",
            "16:9",
            "9:16",
            "4:3",
            "1:1",
            "3:4",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "720p",
            "1080p"
        ],
        "durations": [
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
            25,
            26,
            27,
            28,
            29,
            30,
            31,
            32,
            33,
            34,
            35,
            36,
            37,
            38,
            39,
            40,
            41,
            42,
            43,
            44,
            45
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 10,
            "videoRef": 5,
            "audioRef": 5,
            "sourceVideo": 1,
            "sourceAudio": 0
        },
        "maxRefs": 16,
        "variants": [
            {
                "key": "edit",
                "required": [
                    "sourceVideo"
                ],
                "roles": [
                    "sourceVideo",
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 16,
                "roleLimits": {
                    "sourceVideo": 1,
                    "ref": 10,
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {
                    "ratio": [],
                    "duration": []
                }
            },
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 16,
                "roleLimits": {
                    "ref": 10,
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 10,
                "roleLimits": {
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "reference_audio",
                "required": [
                    "audioRef"
                ],
                "roles": [
                    "audioRef"
                ],
                "maxRefs": 5,
                "roleLimits": {
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 45.0,
                "maxTotalSec": 45.0
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 45.0,
                "maxTotalSec": 45.0
            },
            "sourceVideo": {
                "minSec": 2.0,
                "maxSec": 45.0,
                "maxTotalSec": null
            }
        }
    },
    "wand-vega-1-5-pro": {
        "description": "Cinematic 4–30 second videos from text, frames, or image, video and audio references.",
        "promptPolicy": "required",
        "promptMaxChars": 10000,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": false,
        "ratios": [
            "21:9",
            "16:9",
            "9:16",
            "4:3",
            "1:1",
            "3:4",
            "adaptive"
        ],
        "resolutions": [
            "720p",
            "1080p"
        ],
        "durations": [
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
            25,
            26,
            27,
            28,
            29,
            30
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 10,
            "videoRef": 5,
            "audioRef": 5,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 16,
        "variants": [
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 16,
                "roleLimits": {
                    "ref": 10,
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 10,
                "roleLimits": {
                    "videoRef": 5,
                    "audioRef": 5
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": 2,
                "roleLimits": {},
                "paramOptions": {
                    "ratio": []
                }
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 30.0,
                "maxTotalSec": null
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 30.0,
                "maxTotalSec": 30.0
            }
        }
    },
    "wand-vega-1-0-pro": {
        "description": "4–15 second videos from text, frames, or image, video and audio references.",
        "promptPolicy": "required",
        "promptMaxChars": 10000,
        "soundFlag": true,
        "defaultGenerateAudio": true,
        "negativePrompt": false,
        "ratios": [
            "21:9",
            "16:9",
            "9:16",
            "4:3",
            "1:1",
            "3:4",
            "adaptive"
        ],
        "resolutions": [
            "720p",
            "1080p"
        ],
        "durations": [
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 1,
            "ref": 9,
            "videoRef": 3,
            "audioRef": 3,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 15,
        "variants": [
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 15,
                "roleLimits": {
                    "ref": 9,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 6,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame",
                    "endFrame"
                ],
                "maxRefs": 2,
                "roleLimits": {},
                "paramOptions": {
                    "ratio": []
                }
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "videoRef": {
                "minSec": 2.0,
                "maxSec": 15.0,
                "maxTotalSec": 15.0
            },
            "audioRef": {
                "minSec": 2.0,
                "maxSec": 15.0,
                "maxTotalSec": 15.0
            }
        }
    },
    "gemini-omni-flash-1.2": {
        "description": "Generate 3–15 second videos up to 4K, or edit a video up to 15 s.",
        "promptPolicy": "required",
        "promptMaxChars": 20000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16"
        ],
        "resolutions": [
            "360p",
            "720p",
            "1080p",
            "4k"
        ],
        "durations": [
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720p",
            "duration": 8,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 0,
            "ref": 10,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 1,
            "sourceAudio": 0
        },
        "maxRefs": 10,
        "variants": [
            {
                "key": "edit",
                "required": [
                    "sourceVideo"
                ],
                "roles": [
                    "sourceVideo"
                ],
                "maxRefs": 1,
                "roleLimits": {
                    "sourceVideo": 1
                },
                "paramOptions": {
                    "ratio": [],
                    "duration": []
                }
            },
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref"
                ],
                "maxRefs": 10,
                "roleLimits": {
                    "ref": 10
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "sourceVideo": {
                "minSec": 0.0,
                "maxSec": 15.0,
                "maxTotalSec": null
            }
        }
    },
    "gemini-omni-flash-1.2-upscale": {
        "description": "Upscale a video up to 15 s to 720p, 1080p or 4K.",
        "promptPolicy": "unsupported",
        "promptMaxChars": 4000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [],
        "resolutions": [
            "720p",
            "1080p",
            "4k"
        ],
        "durations": [],
        "counts": [],
        "defaults": {
            "ratio": "",
            "resolution": "1080p",
            "duration": null,
            "count": 1
        },
        "roleMax": {
            "startFrame": 0,
            "endFrame": 0,
            "ref": 0,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 1,
            "sourceAudio": 0
        },
        "maxRefs": null,
        "variants": [
            {
                "key": "upscale",
                "required": [
                    "sourceVideo"
                ],
                "roles": [
                    "sourceVideo"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {
            "sourceVideo": {
                "minSec": 0.0,
                "maxSec": 15.0,
                "maxTotalSec": null
            }
        }
    },
    "heygen-video-1": {
        "description": "Create 5–15 second videos with sound from text, a first frame, or mixed image, video and audio references.",
        "promptPolicy": "required",
        "promptMaxChars": 16000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "1:1",
            "4:3",
            "3:4",
            "21:9",
            "adaptive"
        ],
        "resolutions": [
            "480p",
            "768p",
            "1080p",
            "2k"
        ],
        "durations": [
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "480p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 0,
            "ref": 9,
            "videoRef": 3,
            "audioRef": 3,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": 12,
        "variants": [
            {
                "key": "reference",
                "required": [
                    "ref"
                ],
                "roles": [
                    "ref",
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 12,
                "roleLimits": {
                    "ref": 9,
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "reference_video",
                "required": [
                    "videoRef"
                ],
                "roles": [
                    "videoRef",
                    "audioRef"
                ],
                "maxRefs": 6,
                "roleLimits": {
                    "videoRef": 3,
                    "audioRef": 3
                },
                "paramOptions": {}
            },
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame"
                ],
                "maxRefs": 1,
                "roleLimits": {},
                "paramOptions": {
                    "ratio": []
                }
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {
                    "ratio": [
                        "16:9",
                        "9:16",
                        "1:1",
                        "4:3",
                        "3:4",
                        "21:9"
                    ]
                }
            }
        ],
        "refDurationLimits": {}
    },
    "grok-imagine-video": {
        "description": "Grok Imagine clips with native audio from text or a start frame.",
        "promptPolicy": "required",
        "promptMaxChars": 4000,
        "soundFlag": false,
        "defaultGenerateAudio": false,
        "negativePrompt": false,
        "ratios": [
            "16:9",
            "9:16",
            "1:1",
            "4:3",
            "3:4",
            "21:9"
        ],
        "resolutions": [
            "480p",
            "720p",
            "1080p"
        ],
        "durations": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15
        ],
        "counts": [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8
        ],
        "defaults": {
            "ratio": "16:9",
            "resolution": "720p",
            "duration": 5,
            "count": 1
        },
        "roleMax": {
            "startFrame": 1,
            "endFrame": 0,
            "ref": 0,
            "videoRef": 0,
            "audioRef": 0,
            "sourceVideo": 0,
            "sourceAudio": 0
        },
        "maxRefs": null,
        "variants": [
            {
                "key": "i2v",
                "required": [
                    "startFrame"
                ],
                "roles": [
                    "startFrame"
                ],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            },
            {
                "key": "t2v",
                "required": [],
                "roles": [],
                "maxRefs": null,
                "roleLimits": {},
                "paramOptions": {}
            }
        ],
        "refDurationLimits": {}
    }
};

const IMAGE_SIZE_OPTIONS = ['1K', '2K', '4K'];
const IMAGE_QUALITY_OPTIONS = ['low', 'medium', 'high'];
const IMAGE_MAX_QUALITY_OPTIONS = [...IMAGE_QUALITY_OPTIONS, 'xhigh', 'max'];
const IMAGE_QUALITY_LABELS = { low: '低', medium: '中', high: '高', xhigh: '超高', max: '最高' };
const BASE_IMAGE_RATIOS = ['1:1', '4:3', '3:4', '5:4', '4:5', '3:2', '2:3', '16:9', '9:16', '21:9'];
const SEEDREAM_IMAGE_RATIOS = ['9:21', '9:16', '2:3', '3:4', '1:1', '4:3', '3:2', '16:9', '21:9'];
const GEMINI_LITE_IMAGE_RATIOS = ['8:1', '4:1', '21:9', '16:9', '3:2', '4:3', '5:4', '1:1'];
const GEMINI_EXTENDED_IMAGE_RATIOS = ['auto', ...BASE_IMAGE_RATIOS, '1:4', '4:1', '1:8', '8:1'];
const GPT_IMAGE_CAPS = {
    ratios: ['1:1', '3:1', '21:9', '16:9', '3:2', '4:3', '6:5', '4:5', '3:4', '2:3', '9:16', '1:3'],
    sizes: IMAGE_SIZE_OPTIONS,
    supportsQuality: true,
};
const GPT_IMAGE_STANDARD_CAPS = { ...GPT_IMAGE_CAPS, invalidQualityFallback: 'high' };
const GPT_IMAGE_MAX_CAPS = { ...GPT_IMAGE_CAPS, qualities: IMAGE_MAX_QUALITY_OPTIONS };
const IMAGE_MODEL_CAPS = {
    'gemini-3-pro-image-preview': {
        ratios: ['auto', ...BASE_IMAGE_RATIOS],
        sizes: IMAGE_SIZE_OPTIONS,
    },
    'gemini-3.1-flash-image-preview': {
        ratios: GEMINI_EXTENDED_IMAGE_RATIOS,
        sizes: IMAGE_SIZE_OPTIONS,
    },
    'gemini-3.1-flash-lite-image': {
        ratios: GEMINI_LITE_IMAGE_RATIOS,
        sizes: ['1K'],
    },
    'gemini-nano-banana-2.1': {
        ratios: GEMINI_EXTENDED_IMAGE_RATIOS,
        sizes: IMAGE_SIZE_OPTIONS,
        maxRefs: 14,
    },
    'gemini-nano-banana-3': {
        ratios: GEMINI_EXTENDED_IMAGE_RATIOS,
        sizes: IMAGE_SIZE_OPTIONS,
        maxRefs: 14,
    },
    'gpt-image-2': GPT_IMAGE_CAPS,
    'gpt-image-2.5-flare': GPT_IMAGE_STANDARD_CAPS,
    'gpt-image-2.5-sunburst': GPT_IMAGE_STANDARD_CAPS,
    'seedream-5-pro': {
        ratios: SEEDREAM_IMAGE_RATIOS,
        sizes: ['1K', '2K'],
    },
    'gpt-image-2.5-flare-max': GPT_IMAGE_MAX_CAPS,
    'gpt-image-2.5-sunburst-max': GPT_IMAGE_MAX_CAPS,
    'gpt-image-2.6-flare': { ...GPT_IMAGE_STANDARD_CAPS, maxRefs: 16 },
    'gpt-image-2.6-sunburst': { ...GPT_IMAGE_STANDARD_CAPS, maxRefs: 16 },
    'gpt-image-2.6-flare-max': { ...GPT_IMAGE_MAX_CAPS, maxRefs: 16 },
    'gpt-image-2.6-sunburst-max': { ...GPT_IMAGE_MAX_CAPS, maxRefs: 16 },
};

const app = createApp({
    setup() {
        const tab = ref('image');
        const mobileQuery = window.matchMedia?.('(max-width: 1023px), (pointer: coarse) and (max-height: 540px)');
        const mobile = ref(!!mobileQuery?.matches);
        const mobilePage = ref('gallery');
        const advanced = ref(false);
        const galleryScroll = ref(null);
        const chatPanel = ref(null);
        const mobileEntries = [
            { id: 'gallery', label: '画廊', icon: 'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 17l5-5 4 4 4-6 5 7M8 8h.1' },
            { id: 'generate', label: '生成', icon: 'M4 20l2-6L17 3l4 4-11 11-6 2Zm10-14 4 4M14 21h7' },
            { id: 'chat', label: 'AI 对话', icon: 'M5 3h14q2 0 2 2v11q0 2-2 2H9l-6 4V5q0-2 2-2ZM8 9h8M8 13h5' },
        ];
        const switchPage = page => {
            showLogs.value = false;
            mobilePage.value = page;
        };
        const syncViewport = () => {
            mobile.value = !!mobileQuery?.matches;
            const viewport = window.visualViewport;
            const root = document.documentElement;
            if (mobile.value && viewport && viewport.scale === 1) {
                root.style.setProperty('--screen-height', `${viewport.height}px`);
                root.style.setProperty('--screen-top', `${viewport.offsetTop}px`);
            } else {
                root.style.removeProperty('--screen-height');
                root.style.removeProperty('--screen-top');
            }
        };
        onMounted(() => {
            syncViewport();
            mobileQuery?.addEventListener('change', syncViewport);
            window.visualViewport?.addEventListener('resize', syncViewport);
            window.visualViewport?.addEventListener('scroll', syncViewport);
        });
        onBeforeUnmount(() => {
            mobileQuery?.removeEventListener('change', syncViewport);
            window.visualViewport?.removeEventListener('resize', syncViewport);
            window.visualViewport?.removeEventListener('scroll', syncViewport);
        });
        const showSubmittedTask = () => {
            if (!mobile.value || mobilePage.value !== 'generate') return;
            switchPage('gallery');
            Vue.nextTick(() => galleryScroll.value?.scrollTo(0, 0));
        };
        const sendPreviewToChat = async () => {
            const item = selectedResult.value;
            if (!item?.url || item.type !== 'image') return;
            closePreview();
            switchPage('chat');
            await Vue.nextTick();
            chatPanel.value.attachGalleryImage({ taskId: item.taskId || item.id, name: item.filename,
                thumbnailUrl: item.thumbnailUrl || item.thumbnail_url });
        };
        const isSubmitting = ref(false);
        const currentLogs = ref([]);
        const currentResult = ref(null);
        const results = ref([]);
        const selectedResult = ref(null);
        const previewImageScale = ref(1);
        const previewImagePan = reactive({ x: 0, y: 0 });
        const previewImageDrag = reactive({
            active: false,
            pointerId: null,
            startX: 0,
            startY: 0,
            startPanX: 0,
            startPanY: 0,
        });
        const previewImageTransformOrigin = ref('center center');
        const showLogs = ref(false);
        const showSystemConfig = ref(false);
        const configLoaded = ref(false);
        const currentPage = ref(1);
        const totalItems = ref(0);
        const totalPages = ref(1);
        const galleryFilters = [
            { value: 'all', label: '全部' }, { value: 'assets', label: '资产' },
            { value: 'image', label: '图片' }, { value: 'video', label: '视频' },
            { value: 'errors', label: '报错' },
        ];
        const galleryFilter = ref('assets');
        try {
            const saved = localStorage.getItem('media-tester.gallery-filter');
            if (galleryFilters.some(item => item.value === saved)) galleryFilter.value = saved;
        } catch (_) {}
        const galleryLoading = ref(false);
        const galleryError = ref('');
        const submissionError = ref('');
        const taskActionError = ref('');
        const endingTasks = reactive(new Set());
        let galleryRequestId = 0;
        const trackedTasks = reactive(new Map());
        const galleryEmptyText = computed(() => ({
            all: '暂无任务记录', assets: '暂无资产', image: '暂无图片资产',
            video: '暂无视频资产', errors: '暂无报错记录',
        }[galleryFilter.value]));
        const matchesGalleryFilter = (item) => {
            if (galleryFilter.value === 'all') return true;
            if (galleryFilter.value === 'errors') return ['failed', 'error'].includes(item.status);
            return item.status === 'completed' && !!String(item.url || '').trim()
                && ['image', 'video'].includes(item.type)
                && (galleryFilter.value === 'assets' || galleryFilter.value === item.type);
        };
        const pageSize = 20;
        let saveConfigTimer = null;
        const activePolls = new Map();
        const videoReferenceFiles = ref([]);
        const audioReferenceFiles = ref([]);
        const referenceImages = reactive({ image: [], video: [] });
        const referenceControllers = new Map();

        const isActiveTask = item => ['starting', 'pending', 'running'].includes(item.status);
        const isLoading = computed(() => [...trackedTasks.values()].some(isActiveTask));
        const paginatedResults = computed(() => {
            // Active previews stay visible across filters/pages, including local placeholders.
            const active = [...trackedTasks.values(), ...results.value].filter(isActiveTask);
            const filtered = results.value.filter(item => !isActiveTask(item) && matchesGalleryFilter(item));
            const seen = new Set();
            return [...active, ...filtered].filter(item => {
                const key = item.taskId || item.id;
                if (seen.has(key)) return false;
                seen.add(key);
                return true;
            });
        });

        const countReferenceUrls = (value) => String(value || '')
            .split('\n')
            .map(item => item.trim())
            .filter(Boolean)
            .length;
        const imageReferenceCount = computed(() => referenceImages.image.length);
        const videoReferenceCount = computed(() => referenceImages.video.length);
        const videoUrlReferenceCount = computed(() => countReferenceUrls(video.videoUrls) + videoReferenceFiles.value.length);
        const audioUrlReferenceCount = computed(() => countReferenceUrls(video.audioUrls) + audioReferenceFiles.value.length);
        const totalVideoMediaReferenceCount = computed(() => (
            videoReferenceCount.value + videoUrlReferenceCount.value + audioUrlReferenceCount.value
        ));
        const previewImageStyle = computed(() => ({
            transform: `translate3d(${previewImagePan.x}px, ${previewImagePan.y}px, 0) scale(${previewImageScale.value})`,
            transformOrigin: previewImageTransformOrigin.value,
            cursor: previewImageScale.value > 1 ? (previewImageDrag.active ? 'grabbing' : 'grab') : 'zoom-in',
            transition: previewImageDrag.active ? 'none' : 'transform 100ms ease-out',
            userSelect: 'none',
        }));

        const config = reactive({
            baseUrl: 'https://api.pixellelabs.com',
            enableProxy: true,
            proxyUrl: 'http://127.0.0.1:10808',
            gptImage2ApiKey: '',
            creation: { imageDefaultsVersion: 2, image: '', video: '', image_enabled: true, video_enabled: true, image_size: '2K', aspect_ratio: 'subject', duration: 5, optimize: 'smart' },
            gptImage25FlareApiKey: '',
            gptImage25SunburstApiKey: '',
            gptImage25FlareMaxApiKey: '',
            gptImage25SunburstMaxApiKey: '',
            gptImage26FlareApiKey: '',
            gptImage26SunburstApiKey: '',
            gptImage26FlareMaxApiKey: '',
            gptImage26SunburstMaxApiKey: '',
            seedreamImageApiKey: '',
            gemini3ProImageApiKey: '',
            gemini31FlashImageApiKey: '',
            gemini31FlashLiteImageApiKey: '',
            geminiNanoBanana21ApiKey: '',
            geminiNanoBanana3ApiKey: '',
            videoApiKeys: Object.fromEntries(Object.keys(VIDEO_MODEL_CAPS).map(model => [model, ''])),
            chatProviders: {
                deepseek: { baseUrl: 'https://api.deepseek.com', apiKey: '', models: '' },
                gpt: { baseUrl: 'https://api.openai.com/v1', apiKey: '', models: '' },
            },
        });

        const authSettings = reactive({
            username: 'admin',
            newPassword: '',
            message: '',
        });

        const systemSettings = reactive({
            saving: false,
            message: '',
        });

        const image = reactive({
            model: 'gemini-3-pro-image-preview',
            prompt: '电影感山间日出，云雾缓慢流动',
            aspectRatio: '16:9',
            size: '2K',
            quality: 'medium',
            imageUrls: ''
        });

        const video = reactive({
            model: 'kling-4-5',
            variant: '',
            prompt: '电影感蜂鸟飞过阳光花园',
            aspectRatio: '16:9',
            resolution: '1080p',
            duration: 5,
            count: 1,
            sourceVideo: '',
            sourceVideoFile: null,
            videoReference: '',
            imageUrls: '',
            videoUrls: '',
            audioUrls: '',
            generateAudio: null,
            promptEnhance: false,
            negativePrompt: '',
        });

        // 首帧 / 尾帧槽位（单选角色，交互参考参考图：支持从画廊拖入、拖入本地图片、手动填写 URL）
        const FRAME_ROLE_LABELS = { startFrame: '首帧图片', endFrame: '尾帧图片' };
        const FRAME_ROLE_SHORTS = { startFrame: '首帧', endFrame: '尾帧' };
        const createFrameSlot = () => ({
            url: '', file: null, fileKey: '', name: '', source: '', thumbnailUrl: '',
            localPreview: '', error: '', notice: '',
        });
        const videoFrames = reactive({
            startFrame: createFrameSlot(),
            endFrame: createFrameSlot(),
        });

        const imageModelOptions = Object.keys(IMAGE_MODEL_CAPS);
        const videoModelOptions = Object.keys(VIDEO_MODEL_CAPS);
        const currentImageCapability = computed(() => IMAGE_MODEL_CAPS[image.model] || IMAGE_MODEL_CAPS['gemini-3-pro-image-preview']);
        const imageAspectRatios = computed(() => currentImageCapability.value.ratios);
        const imageSizeOptions = computed(() => currentImageCapability.value.sizes || IMAGE_SIZE_OPTIONS);
        const imageSupportsQuality = computed(() => currentImageCapability.value.supportsQuality === true);
        const imageQualityOptions = computed(() => currentImageCapability.value.qualities || IMAGE_QUALITY_OPTIONS);
        const DEFAULT_VIDEO_MODEL = Object.keys(VIDEO_MODEL_CAPS)[0];
        const currentVideoCapability = computed(() => VIDEO_MODEL_CAPS[video.model] || VIDEO_MODEL_CAPS[DEFAULT_VIDEO_MODEL]);
        const currentVideoVariant = computed(() => {
            const cap = currentVideoCapability.value;
            return cap.variants.find(item => item.key === video.variant) || null;
        });
        const videoVariantOptions = computed(() => [
            { value: '', label: '自动（按已填素材）' },
            ...currentVideoCapability.value.variants.map(item => ({ value: item.key, label: item.key })),
        ]);
        const videoOptionList = (name) => {
            const cap = currentVideoCapability.value;
            const base = { ratio: cap.ratios, resolution: cap.resolutions, duration: cap.durations, count: cap.counts }[name] || [];
            const variant = currentVideoVariant.value;
            if (variant && Object.prototype.hasOwnProperty.call(variant.paramOptions || {}, name)) {
                const allowed = new Set(variant.paramOptions[name] || []);
                return base.filter(item => allowed.has(item));
            }
            return base;
        };
        const videoRatioOptions = computed(() => videoOptionList('ratio'));
        const videoResolutionOptions = computed(() => videoOptionList('resolution'));
        const videoDurationOptions = computed(() => videoOptionList('duration'));
        const videoCountOptions = computed(() => videoOptionList('count'));
        const videoSoundEnabled = computed(() => currentVideoCapability.value.soundFlag === true);
        const videoNegativePromptEnabled = computed(() => currentVideoCapability.value.negativePrompt === true);
        const videoPromptPolicy = computed(() => currentVideoCapability.value.promptPolicy || 'required');
        const videoGenerateAudio = computed({
            get: () => video.generateAudio === null || video.generateAudio === undefined
                ? Boolean(currentVideoCapability.value.defaultGenerateAudio)
                : Boolean(video.generateAudio),
            set: (value) => { video.generateAudio = Boolean(value); },
        });
        const VIDEO_SINGLE_ROLES = ['startFrame', 'endFrame', 'sourceVideo', 'sourceAudio'];
        const videoRoleAllowed = (role) => {
            const cap = currentVideoCapability.value;
            const variant = currentVideoVariant.value;
            if (variant) return (variant.roles || []).includes(role);
            return Number((cap.roleMax || {})[role] || 0) > 0;
        };
        const videoRoleMax = (role) => {
            const cap = currentVideoCapability.value;
            const variant = currentVideoVariant.value;
            if (variant) {
                if (!(variant.roles || []).includes(role)) return 0;
                if (VIDEO_SINGLE_ROLES.includes(role)) return 1;
                const limit = (variant.roleLimits || {})[role];
                const maxRefs = variant.maxRefs;
                if (limit !== undefined && limit !== null && maxRefs !== undefined && maxRefs !== null) return Math.min(limit, maxRefs);
                if (limit !== undefined && limit !== null) return limit;
                if (maxRefs !== undefined && maxRefs !== null) return maxRefs;
                return 1;
            }
            return Number((cap.roleMax || {})[role] || 0);
        };
        const videoRefDurationHint = (role) => {
            const lim = (currentVideoCapability.value.refDurationLimits || {})[role];
            if (!lim) return '';
            const parts = [];
            if (lim.minSec !== null && lim.minSec !== undefined) parts.push(`最短 ${lim.minSec}s`);
            if (lim.maxSec !== null && lim.maxSec !== undefined) parts.push(`最长 ${lim.maxSec}s`);
            if (lim.maxTotalSec !== null && lim.maxTotalSec !== undefined) parts.push(`合计不超过 ${lim.maxTotalSec}s`);
            return parts.length ? `（${parts.join('，')}）` : '';
        };

        const defaultImageSize = (sizes) => sizes.includes('2K') ? '2K' : sizes[0];

        const normalizeImageSettings = () => {
            if (!IMAGE_MODEL_CAPS[image.model]) image.model = 'gemini-3-pro-image-preview';
            const cap = currentImageCapability.value;
            if (!cap.ratios.includes(image.aspectRatio)) image.aspectRatio = cap.ratios[0];
            const sizes = cap.sizes || IMAGE_SIZE_OPTIONS;
            if (!sizes.includes(image.size)) image.size = defaultImageSize(sizes);
            if (imageSupportsQuality.value && !imageQualityOptions.value.includes(image.quality)) {
                image.quality = cap.invalidQualityFallback || 'medium';
            }
        };

        // ------------------------------------------------------------------
        // 首帧 / 尾帧槽位操作（与参考图的 onReferenceDrop 对齐）
        //   - 画廊拖入：直接用 R2 url + thumbnailUrl（提交时后端原样保留 R2 地址）
        //   - 本地文件：保留 File，提交时走 start_frame_file / end_frame_file 上传 R2
        //   - URL 文本：只填 URL，提交时走 start_frame / end_frame（外链由后端转存 R2）
        // ------------------------------------------------------------------
        const frameSlot = (role) => (role in videoFrames ? videoFrames[role] : null);

        const revokeFramePreview = (slot) => {
            if (slot && slot.localPreview) {
                URL.revokeObjectURL(slot.localPreview);
                slot.localPreview = '';
            }
        };

        const resetFrameSlot = (slot, fields = {}) => {
            if (!slot) return;
            revokeFramePreview(slot);
            Object.assign(slot, createFrameSlot(), fields);
        };

        const clearVideoFrame = (role) => {
            const slot = frameSlot(role);
            if (!slot) return;
            if (!slot.url && !slot.file && !slot.name && !slot.error && !slot.notice && !slot.source && !slot.thumbnailUrl) return;
            resetFrameSlot(slot);
        };

        const frameHasValue = (role) => {
            const slot = frameSlot(role);
            return Boolean(slot && (slot.file || String(slot.url || '').trim()));
        };

        const frameUrlName = (url) => String(url || '').split('/').pop()?.split('?')[0] || 'URL 图片';

        const setVideoFrameFile = (role, file, extraCount = 0) => {
            const slot = frameSlot(role);
            if (!slot) return;
            if (!file) { clearVideoFrame(role); return; }
            const label = FRAME_ROLE_SHORTS[role] || '图片';
            const validType = String(file.type || '').startsWith('image/');
            const tooLarge = Number(file.size || 0) > 20 * 1024 * 1024;
            if (!validType || tooLarge) {
                resetFrameSlot(slot, {
                    name: file.name || '本地文件',
                    source: 'local',
                    error: !validType ? `${label}仅支持图片文件（JPG / PNG / WebP / GIF）` : `${label}不能超过 20 MB`,
                });
                return;
            }
            resetFrameSlot(slot, {
                file,
                fileKey: `${file.name}:${file.size}:${file.lastModified}`,
                name: file.name || '本地图片',
                source: 'local',
                localPreview: URL.createObjectURL(file),
                notice: extraCount > 0 ? `一次只能放入 1 张图片，已使用第一张（共拖入 ${extraCount + 1} 个文件）` : '',
            });
        };

        const setVideoFrameFromGallery = (role, item) => {
            const slot = frameSlot(role);
            if (!slot) return;
            const url = String(item && item.url || '').trim();
            if (!/^https?:\/\//i.test(url)) {
                slot.error = '只能拖入已完成的画廊图片（需要 http/https 图片地址）';
                return;
            }
            const thumbnailUrl = String(item.thumbnailUrl || '').trim();
            resetFrameSlot(slot, {
                url,
                thumbnailUrl: /^https?:\/\//i.test(thumbnailUrl) ? thumbnailUrl : '',
                name: String(item.name || '').trim() || frameUrlName(url),
                source: 'gallery',
            });
        };

        const setVideoFrameFromUrl = (role, text) => {
            const slot = frameSlot(role);
            if (!slot) return;
            const url = String(text || '').split(/\r?\n/).map(line => line.trim()).find(Boolean) || '';
            if (!url) return;
            if (!/^https?:\/\//i.test(url)) {
                slot.error = '图片地址必须是完整的 HTTP(S) URL';
                return;
            }
            resetFrameSlot(slot, { url, name: frameUrlName(url), source: 'url' });
        };

        // 手动编辑 URL 输入框：以文本为准，清掉本地文件 / 画廊缩略图状态
        const setVideoFrameUrl = (role, value) => {
            const slot = frameSlot(role);
            if (!slot) return;
            const url = String(value || '').trim();
            revokeFramePreview(slot);
            slot.url = String(value || '');
            slot.file = null;
            slot.fileKey = '';
            slot.thumbnailUrl = '';
            slot.error = '';
            slot.notice = '';
            if (!url) {
                slot.source = '';
                slot.name = '';
            } else {
                slot.source = 'url';
                slot.name = frameUrlName(url);
            }
        };

        // 拖拽放下：本地文件 > 画廊图片 > URL/纯文本
        const onVideoFrameDrop = (role, event) => {
            const slot = frameSlot(role);
            const transfer = event && event.dataTransfer;
            if (!slot || !transfer) return;
            if (event.preventDefault) event.preventDefault();
            if (transfer.files && transfer.files.length) {
                const files = Array.from(transfer.files);
                setVideoFrameFile(role, files[0], Math.max(0, files.length - 1));
                return;
            }
            const gallery = transfer.getData('application/x-media-tester-image');
            if (gallery) {
                try {
                    setVideoFrameFromGallery(role, JSON.parse(gallery));
                    return;
                } catch (_) { /* 回退到 URL 文本 */ }
            }
            const url = transfer.getData('application/x-media-tester-url') || transfer.getData('text/plain');
            if (url && url.trim()) {
                setVideoFrameFromUrl(role, url);
                return;
            }
            slot.error = '未识别到图片：请拖入画廊图片、本地图片文件，或可直接粘贴的图片 URL';
        };

        const onVideoFrameFilePick = (role, file) => {
            setVideoFrameFile(role, file || null);
        };

        const appendVideoFrameField = (payload, role, urlField, fileField) => {
            const slot = frameSlot(role);
            if (!slot) return;
            if (slot.file) {
                payload.append(fileField, slot.file, slot.file.name || `${role}.png`);
                return;
            }
            const url = String(slot.url || '').trim();
            if (url) payload.append(urlField, url);
        };

        const serializeVideoFrames = () => Object.fromEntries(['startFrame', 'endFrame'].map(role => {
            const slot = frameSlot(role);
            return [role, {
                url: slot ? slot.url || '' : '',
                thumbnailUrl: slot ? slot.thumbnailUrl || '' : '',
                name: slot ? slot.name || '' : '',
                source: slot ? slot.source || '' : '',
            }];
        }));

        const restoreVideoFrames = (savedVideo) => {
            const savedFrames = savedVideo && savedVideo.frames && typeof savedVideo.frames === 'object' ? savedVideo.frames : null;
            ['startFrame', 'endFrame'].forEach(role => {
                const slot = frameSlot(role);
                if (!slot) return;
                resetFrameSlot(slot);
                const saved = savedFrames && savedFrames[role] && typeof savedFrames[role] === 'object' ? savedFrames[role] : null;
                let url = '';
                let thumbnailUrl = '';
                let name = '';
                let source = '';
                if (saved) {
                    url = String(saved.url || '').trim();
                    thumbnailUrl = String(saved.thumbnailUrl || '').trim();
                    name = String(saved.name || '').trim();
                    source = String(saved.source || '').trim();
                } else if (typeof savedVideo?.[role] === 'string') {
                    // 旧配置兼容：video.startFrame / video.endFrame 字符串
                    url = savedVideo[role].trim();
                }
                if (!/^https?:\/\//i.test(url)) return;
                if (!/^https?:\/\//i.test(thumbnailUrl)) thumbnailUrl = '';
                slot.url = url;
                slot.thumbnailUrl = thumbnailUrl;
                slot.name = name || frameUrlName(url);
                slot.source = ['local', 'gallery', 'url'].includes(source) ? (source === 'local' ? 'url' : source) : (thumbnailUrl ? 'gallery' : 'url');
            });
        };

        const normalizeVideoSettings = () => {
            if (!VIDEO_MODEL_CAPS[video.model]) video.model = DEFAULT_VIDEO_MODEL;
            const cap = currentVideoCapability.value;
            if (video.variant && !cap.variants.some(item => item.key === video.variant)) video.variant = '';
            const ratios = videoRatioOptions.value;
            if (ratios.length && !ratios.includes(video.aspectRatio)) {
                video.aspectRatio = ratios.includes(cap.defaults.ratio) ? cap.defaults.ratio : ratios[0];
            }
            const resolutions = videoResolutionOptions.value;
            if (resolutions.length && !resolutions.includes(video.resolution)) {
                video.resolution = resolutions.includes(cap.defaults.resolution) ? cap.defaults.resolution : resolutions[0];
            }
            const durations = videoDurationOptions.value;
            if (durations.length) {
                const value = Number(video.duration);
                if (!durations.includes(value)) {
                    video.duration = durations.includes(cap.defaults.duration) ? cap.defaults.duration : durations[0];
                }
            }
            const counts = videoCountOptions.value;
            if (counts.length) {
                const value = Number(video.count) || 1;
                if (!counts.includes(value)) video.count = counts.includes(cap.defaults.count) ? cap.defaults.count : counts[0];
            }
            if (!videoNegativePromptEnabled.value) video.negativePrompt = '';
            if (!videoRoleAllowed('startFrame')) clearVideoFrame('startFrame');
            if (!videoRoleAllowed('endFrame')) clearVideoFrame('endFrame');
            if (!videoRoleAllowed('sourceVideo')) { video.sourceVideo = ''; video.sourceVideoFile = null; }
            if (!videoRoleAllowed('videoRef')) { video.videoUrls = ''; videoReferenceFiles.value = []; }
            if (!videoRoleAllowed('audioRef')) { video.audioUrls = ''; audioReferenceFiles.value = []; }
            if (!videoRoleAllowed('ref')) { referenceImages.video = []; syncReferenceUrls('video'); }
        };

        onMounted(async () => {
            const authenticated = await loadAuthStatus();
            if (!authenticated) return;
            await loadSavedConfig();
            configLoaded.value = true;
            await loadPersistedTasks();
        });

        const loadAuthStatus = async () => {
            try {
                const res = await fetch('/api/auth/status');
                const data = await res.json();
                if (!res.ok || !data.authenticated) {
                    window.location.href = '/login';
                    return false;
                }
                if (data.username) {
                    authSettings.username = data.username;
                }
                return true;
            } catch (e) {
                window.location.href = '/login';
                return false;
            }
        };

        const logout = async () => {
            await fetch('/api/auth/logout', { method: 'POST' }).catch(() => {});
            activePolls.forEach(interval => clearInterval(interval));
            activePolls.clear();
            trackedTasks.clear();
            ++galleryRequestId;
            configLoaded.value = false;
            showSystemConfig.value = false;
            results.value = [];
            currentResult.value = null;
            currentLogs.value = [];
            window.location.href = '/login';
        };

        const updateAuth = async () => {
            authSettings.message = '';
            const res = await fetch('/api/auth/update', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    username: authSettings.username,
                    password: authSettings.newPassword,
                }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.message || '保存登录配置失败');
            authSettings.username = data.username || authSettings.username;
            authSettings.newPassword = '';
            authSettings.message = '登录配置已保存。';
            return data;
        };

        const openSystemConfig = () => {
            systemSettings.message = '';
            showSystemConfig.value = true;
        };

        // 右侧 AI 对话栏“打开系统配置”按钮通过自定义事件唤起本弹窗
        window.addEventListener('mt:open-system-config', openSystemConfig);

        const closeSystemConfig = () => {
            showSystemConfig.value = false;
        };

        const serializeConfig = () => ({
            baseUrl: config.baseUrl,
            enableProxy: config.enableProxy,
            proxyUrl: config.proxyUrl,
            gptImage2ApiKey: config.gptImage2ApiKey,
            creation: { ...config.creation },
            gptImage25FlareApiKey: config.gptImage25FlareApiKey,
            gptImage25SunburstApiKey: config.gptImage25SunburstApiKey,
            gptImage25FlareMaxApiKey: config.gptImage25FlareMaxApiKey,
            gptImage25SunburstMaxApiKey: config.gptImage25SunburstMaxApiKey,
            gptImage26FlareApiKey: config.gptImage26FlareApiKey,
            gptImage26SunburstApiKey: config.gptImage26SunburstApiKey,
            gptImage26FlareMaxApiKey: config.gptImage26FlareMaxApiKey,
            gptImage26SunburstMaxApiKey: config.gptImage26SunburstMaxApiKey,
            seedreamImageApiKey: config.seedreamImageApiKey,
            gemini3ProImageApiKey: config.gemini3ProImageApiKey,
            gemini31FlashImageApiKey: config.gemini31FlashImageApiKey,
            gemini31FlashLiteImageApiKey: config.gemini31FlashLiteImageApiKey,
            geminiNanoBanana21ApiKey: config.geminiNanoBanana21ApiKey,
            geminiNanoBanana3ApiKey: config.geminiNanoBanana3ApiKey,
            videoApiKeys: { ...config.videoApiKeys },
            chatProviders: {
                deepseek: { ...config.chatProviders.deepseek },
                gpt: { ...config.chatProviders.gpt },
            },
        });

        // 视频配置：槽位里的 File / blob 预览不落库，只保存 url / thumbnailUrl / name / source
        const serializeVideoSettings = () => ({ ...video, frames: serializeVideoFrames() });

        const saveCurrentConfig = async () => {
            clearTimeout(saveConfigTimer);
            const payload = JSON.stringify({ config: serializeConfig(), image, video: serializeVideoSettings(),
                referenceImages: Object.fromEntries(['image', 'video'].map(target => [target,
                    referenceImages[target].filter(item => item.status === 'ready').map(item => ({
                        id: item.id, source: item.source, name: item.name, url: item.url,
                        thumbnailUrl: item.thumbnailUrl, sourceUrl: item.sourceUrl,
                    }))])) });
            const res = await fetch('/api/config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: payload,
            });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                throw new Error(data.message || '保存配置失败');
            }
        };

        const saveSystemConfig = async () => {
            systemSettings.saving = true;
            systemSettings.message = '';
            try {
                await saveCurrentConfig();
                await updateAuth();
                systemSettings.message = '系统配置已保存。';
                window.dispatchEvent(new CustomEvent('mt:config-saved'));
            } catch (e) {
                systemSettings.message = e.message || '保存系统配置失败';
            } finally {
                systemSettings.saving = false;
            }
        };

        const applySavedConfig = (savedData) => {
            const savedConfig = savedData.config || {};
            const prefs = { ...savedConfig.creation };
            if (prefs.imageDefaultsVersion !== 2) {
                if (prefs.image_size === '1K') delete prefs.image_size;
                if (prefs.aspect_ratio === '1:1') delete prefs.aspect_ratio;
            }
            Object.assign(config.creation, prefs, { imageDefaultsVersion: 2 });
            Object.keys(config).filter(key => !['videoApiKeys','chatProviders','creation'].includes(key)).forEach(key => {
                if (Object.prototype.hasOwnProperty.call(savedConfig, key)) {
                    config[key] = savedConfig[key];
                }
            });
            if (savedConfig.videoApiKeys && typeof savedConfig.videoApiKeys === 'object' && !Array.isArray(savedConfig.videoApiKeys)) {
                Object.keys(VIDEO_MODEL_CAPS).forEach(model => {
                    if (Object.prototype.hasOwnProperty.call(savedConfig.videoApiKeys, model)) {
                        config.videoApiKeys[model] = savedConfig.videoApiKeys[model] || '';
                    }
                });
            }
            if (savedConfig.chatProviders && typeof savedConfig.chatProviders === 'object' && !Array.isArray(savedConfig.chatProviders)) {
                ['deepseek', 'gpt'].forEach(providerId => {
                    const savedProvider = savedConfig.chatProviders[providerId];
                    if (savedProvider && typeof savedProvider === 'object') {
                        const target = config.chatProviders[providerId];
                        ['baseUrl', 'apiKey', 'models'].forEach(field => {
                            if (Object.prototype.hasOwnProperty.call(savedProvider, field)) {
                                target[field] = savedProvider[field] == null ? '' : String(savedProvider[field]);
                            }
                        });
                    }
                });
            }
            Object.assign(image, savedData.image || {});
            const savedVideo = savedData.video && typeof savedData.video === 'object' ? savedData.video : {};
            Object.keys(video).forEach(key => {
                if (Object.prototype.hasOwnProperty.call(savedVideo, key)) video[key] = savedVideo[key];
            });
            restoreVideoFrames(savedVideo);
            normalizeImageSettings();
            normalizeVideoSettings();
            ['image', 'video'].forEach(target => {
                const saved = savedData.referenceImages?.[target];
                if (Array.isArray(saved)) {
                    referenceImages[target] = saved.filter(item => isReferenceUrl(item.url))
                        .map(item => ({ ...item, status: 'ready' }));
                    syncReferenceUrls(target);
                } else {
                    const source = target === 'image' ? image : video;
                    const urls = source.imageUrls;
                    source.imageUrls = '';
                    addReferenceUrls(target, urls);
                }
            });
        };

        const loadSavedConfig = async () => {
            try {
                const res = await fetch('/api/config');
                const data = await res.json();
                if (res.ok && data.config && Object.keys(data.config).length) {
                    applySavedConfig(data.config);
                }
            } catch (e) {
                console.error('读取数据库配置失败', e);
            }
        };


        const galleryGrid = ref(null);
        const gridWidth = ref(0);
        const visibleBand = ref(0);
        const viewportHeight = ref(900);
        const waterfall = computed(() => {
            const width = gridWidth.value || 360;
            const count = mobile.value ? (width >= 560 ? 4 : 3) : Math.max(4, Math.min(6, Math.floor(width / 205)));
            const gap = mobile.value ? 5 : 12;
            const column = (width - (count - 1) * gap) / count;
            const heights = Array(count).fill(0);
            const cards = paginatedResults.value.map(item => {
                const active = isActiveTask(item);
                const ratio = active && String(item.meta || '').match(/(\d+):(\d+)/);
                const aspect = active ? (ratio ? Number(ratio[1]) / Number(ratio[2]) : 1)
                    : item.thumbnailWidth / item.thumbnailHeight || item.naturalRatio || 16 / 9;
                const media = active ? Math.max(80, (column - 2) / aspect)
                    : item.status === 'completed' ? (column - 2) / aspect : 128;
                const index = heights.indexOf(Math.min(...heights));
                const top = heights[index];
                const bottom = top + media + 2 + (mobile.value ? (active ? 48 : 0) : (active ? 118 : 76));
                heights[index] = bottom + gap;
                return { item, top, bottom, style: { top: `${top}px`, left: `${index * (column + gap)}px`,
                    width: `${column}px`, height: `${bottom - top}px`, '--media-height': `${media}px` } };
            });
            return { height: Math.max(...heights), cards };
        });
        // Scroll updates the mounted window only, not column assignments.
        const visibleCards = computed(() => {
            const start = visibleBand.value * 400;
            return waterfall.value.cards.filter(card => card.bottom >= start - 800 && card.top < start + viewportHeight.value + 1200);
        });
        const measureFallback = (item, image) => {
            if (!item.thumbnailWidth && image.naturalHeight) item.naturalRatio = image.naturalWidth / image.naturalHeight;
        };
        const updateWindow = () => {
            const el = galleryScroll.value;
            if (!el?.clientHeight || !galleryGrid.value) return;
            visibleBand.value = Math.floor(Math.max(0, el.scrollTop - galleryGrid.value.offsetTop) / 400);
            viewportHeight.value = el.clientHeight;
            if (el.scrollHeight - el.scrollTop - el.clientHeight < 600 && !galleryError.value && !selectedResult.value) nextPage();
        };
        let galleryObserver;
        onMounted(() => {
            galleryObserver = new ResizeObserver(() => {
                if (galleryGrid.value?.clientWidth) gridWidth.value = galleryGrid.value.clientWidth;
                updateWindow();
            });
            galleryObserver.observe(galleryScroll.value);
            galleryObserver.observe(galleryGrid.value);
        });
        onBeforeUnmount(() => galleryObserver?.disconnect());

        const loadPersistedTasks = async (page = 1, append = false) => {
            const requestId = ++galleryRequestId;
            galleryLoading.value = true;
            galleryError.value = '';
            try {
                const params = new URLSearchParams({
                    page: String(page),
                    page_size: String(pageSize),
                    filter: galleryFilter.value,
                });
                const res = await fetch(`/api/tasks?${params.toString()}`);
                const data = await res.json();
                if (requestId !== galleryRequestId) return;
                if (!res.ok) throw new Error(data.message || '加载任务失败');
                const batch = (data.tasks || []).map(item => ({
                    id: item.id || item.internal_task_id,
                    taskId: item.taskId || item.internal_task_id || item.id,
                    url: item.url || item.image_url || item.media_url || item.local_url,
                    thumbnailUrl: item.thumbnailUrl || item.thumbnail_url || null,
                    logs: item.logs?.length ? item.logs : [`[系统] 已从数据库加载任务。`],
                    durationSeconds: item.durationSeconds ?? item.duration_seconds ?? null,
                    ...item,
                }));
                const merged = append ? [...results.value, ...batch] : [...batch, ...results.value];
                const ids = new Set();
                results.value = merged.filter(item => {
                    const key = item.taskId || item.id;
                    if (ids.has(key) || !matchesGalleryFilter(item)) return false;
                    ids.add(key);
                    return true;
                });
                currentPage.value = Math.max(currentPage.value, data.page || page);
                totalItems.value = data.total || 0;
                totalPages.value = data.total_pages || 1;
                if (!append && !isLoading.value && results.value.length) {
                    currentResult.value = results.value[0];
                    currentLogs.value = currentResult.value.logs || [];
                } else if (!append && !isLoading.value) {
                    currentResult.value = null;
                    currentLogs.value = [];
                }
                (data.active_tasks || []).forEach(task => {
                    const existing = [...trackedTasks.values()].find(item => item.taskId === task.id);
                    const item = existing || results.value.find(item => item.id === task.id)
                        || { ...task, taskId: task.id, logs: [] };
                    trackedTasks.set(item.id, item);
                    pollTask(task.id, item.id);
                });
            } catch (e) {
                if (requestId !== galleryRequestId) return;
                galleryError.value = e.message || '加载任务失败';
                console.error('加载任务失败', e);
            } finally {
                if (requestId === galleryRequestId) {
                    galleryLoading.value = false;
                    if (galleryGrid.value) Vue.nextTick(updateWindow);
                }
            }
        };

        const refreshTaskList = async () => {
            await setGalleryFilter(galleryFilter.value);
        };

        const setGalleryFilter = async (filter) => {
            if (!galleryFilters.some(item => item.value === filter)) return;
            galleryFilter.value = filter;
            visibleBand.value = 0;
            galleryScroll.value?.scrollTo(0, 0);
            try { localStorage.setItem('media-tester.gallery-filter', filter); } catch (_) {}
            results.value = [];
            totalItems.value = 0;
            totalPages.value = 1;
            currentPage.value = 1;
            await loadPersistedTasks(1);
        };

        watch([config, image, video, referenceImages, videoFrames], () => {
            if (!configLoaded.value) return;
            clearTimeout(saveConfigTimer);
            saveConfigTimer = setTimeout(() => {
                saveCurrentConfig().catch(e => console.error('保存数据库配置失败', e));
            }, 400);
        }, { deep: true });

        watch(() => video.model, normalizeVideoSettings);
        watch(() => video.variant, normalizeVideoSettings);
        watch(() => image.model, normalizeImageSettings);

        const scrollLogs = () => {
            const logContainer = document.querySelector('.overflow-auto.font-mono');
            if (logContainer) {
                setTimeout(() => {
                    logContainer.scrollTop = logContainer.scrollHeight;
                }, 10);
            }
        };

        const pushLog = (msg) => {
            currentLogs.value.push(msg);
            scrollLogs();
        };

        const submitTask = async () => {
            if (isSubmitting.value) return;
            isSubmitting.value = true;

            if (tab.value === 'image') {
                await runImageTask();
            } else {
                await runVideoTask();
            }
        };

        const resolveImageApiKey = (model) => {
            const keyByModel = {
                'gpt-image-2': config.gptImage2ApiKey,
                'gpt-image-2.5-flare': config.gptImage25FlareApiKey,
                'gpt-image-2.5-sunburst': config.gptImage25SunburstApiKey,
                'gpt-image-2.5-flare-max': config.gptImage25FlareMaxApiKey,
                'gpt-image-2.5-sunburst-max': config.gptImage25SunburstMaxApiKey,
                'gpt-image-2.6-flare': config.gptImage26FlareApiKey,
                'gpt-image-2.6-sunburst': config.gptImage26SunburstApiKey,
                'gpt-image-2.6-flare-max': config.gptImage26FlareMaxApiKey,
                'gpt-image-2.6-sunburst-max': config.gptImage26SunburstMaxApiKey,
                'seedream-5-pro': config.seedreamImageApiKey,
                'gemini-3-pro-image-preview': config.gemini3ProImageApiKey,
                'gemini-3.1-flash-image-preview': config.gemini31FlashImageApiKey,
                'gemini-3.1-flash-lite-image': config.gemini31FlashLiteImageApiKey,
                'gemini-nano-banana-2.1': config.geminiNanoBanana21ApiKey,
                'gemini-nano-banana-3': config.geminiNanoBanana3ApiKey,
            };
            return keyByModel[model] || '';
        };

        const resolveVideoApiKey = (model) => config.videoApiKeys[model] || '';

        const appendCommonTaskFields = (formData, source, apiKey, options = {}) => {
            formData.append('base_url', config.baseUrl);
            formData.append('proxy_url', config.enableProxy ? (config.proxyUrl || '') : '');
            formData.append('api_key', apiKey || '');
            formData.append('model', source.model);
            formData.append('prompt', source.prompt);
            if (options.includeAspectRatio !== false) {
                formData.append('aspect_ratio', source.aspectRatio);
            }
            if (options.includeReferences !== false) {
                source.imageUrls.split('\n').map(s => s.trim()).filter(Boolean).forEach(url => {
                    formData.append('image_url', url);
                });
            }
        };

        // sourceVideo 等普通文件字段使用（首帧/尾帧改由 videoFrames 槽位管理）
        const onVideoFileChange = (field, event) => {
            const file = (event.target.files || [])[0] || null;
            video[field] = file;
            event.target.value = '';
        };

        const clearVideoFile = (field) => {
            video[field] = null;
        };

        const onVideoReferenceFilesChange = (event) => {
            videoReferenceFiles.value = Array.from(event.target.files || []);
            event.target.value = '';
        };

        const onAudioReferenceFilesChange = (event) => {
            audioReferenceFiles.value = Array.from(event.target.files || []);
            event.target.value = '';
        };

        const removeVideoReferenceFile = (index) => {
            videoReferenceFiles.value.splice(index, 1);
        };

        const removeAudioReferenceFile = (index) => {
            audioReferenceFiles.value.splice(index, 1);
        };

        const onResultDragStart = (event, item) => {
            if (!item || item.status !== 'completed' || item.type !== 'image' || !item.url) {
                event.preventDefault();
                return;
            }
            event.dataTransfer.effectAllowed = 'copy';
            event.dataTransfer.setData('text/plain', item.url);
            event.dataTransfer.setData('application/x-media-tester-url', item.url);
            event.dataTransfer.setData('application/x-media-tester-image', JSON.stringify({
                taskId: item.taskId || item.id || '',
                url: item.url, thumbnailUrl: item.thumbnailUrl || item.thumbnail_url,
                name: item.filename || item.name || item.model || 'gallery-image.png',
            }));
        };

        // 预览弹窗中的大图：拖拽时先把弹窗变透明（保持 DOM 不删除，避免浏览器中断拖拽），
        // 露出右侧对话框供放置；添加成功则关闭预览，取消则恢复预览。
        const previewDragOut = ref(false);
        let previewDragItem = null;
        let previewDragAccepted = false;

        const onChatImageAttached = () => {
            previewDragAccepted = true;
        };

        const onPreviewImageDragStart = (event, item) => {
            if (!item || selectedResult.value?.type !== 'image' || previewImageScale.value > 1) return;
            onResultDragStart(event, item);
            if (event.defaultPrevented) return;
            previewDragItem = item;
            previewDragAccepted = false;
            previewDragOut.value = true;
        };

        const onPreviewImageDragEnd = () => {
            const item = previewDragItem;
            if (!item) return;
            previewDragItem = null;
            previewDragOut.value = false;
            const accepted = previewDragAccepted;
            previewDragAccepted = false;
            if (accepted && selectedResult.value && selectedResult.value.id === item.id) {
                closePreview();
            }
        };

        const onReferenceDrop = (event, targetName) => {
            if (event.dataTransfer.files.length) {
                addReferenceFiles(targetName, Array.from(event.dataTransfer.files));
                return;
            }
            const gallery = event.dataTransfer.getData('application/x-media-tester-image');
            if (gallery) {
                try {
                    const item = JSON.parse(gallery);
                    if (referenceImages[targetName].some(ref => ref.url === item.url)) return;
                    if (item.thumbnailUrl && isReferenceUrl(item.url)) {
                        referenceImages[targetName].push({ ...item, id: crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`,
                            source: 'gallery', status: 'ready' });
                        syncReferenceUrls(targetName);
                        return;
                    }
                } catch (_) { /* Fall back to importing the dropped URL. */ }
            }
            addReferenceUrls(targetName, event.dataTransfer.getData('application/x-media-tester-url') || event.dataTransfer.getData('text/plain'));
        };

        const syncReferenceUrls = (target) => {
            (target === 'image' ? image : video).imageUrls = referenceImages[target]
                .filter(item => item.status === 'ready').map(item => item.url).join('\n');
        };

        const importReference = async (target, item) => {
            if (referenceControllers.has(item.id)) return;
            const controller = new AbortController();
            referenceControllers.set(item.id, controller);
            item.status = 'loading';
            item.error = '';
            try {
                const payload = new FormData();
                if (item.file) payload.append('image_file', item.file);
                else payload.append('url', item.sourceUrl);
                payload.append('proxy_url', config.enableProxy ? config.proxyUrl : '');
                const res = await fetch('/api/reference-images', { method: 'POST', body: payload, signal: controller.signal });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || '参考图片导入失败');
                if (!referenceImages[target].some(ref => ref.id === item.id)) return;
                if (item.localPreview) URL.revokeObjectURL(item.localPreview);
                Object.assign(item, { url: data.url, thumbnailUrl: data.thumbnailUrl,
                    status: 'ready', localPreview: null, file: null });
                syncReferenceUrls(target);
            } catch (error) {
                if (controller.signal.aborted) return;
                item.status = 'error';
                item.error = error.message || '导入失败';
            } finally {
                referenceControllers.delete(item.id);
            }
        };

        const addReferenceFiles = (target, files) => {
            files.forEach(file => {
                const key = `${file.name}:${file.size}:${file.lastModified}`;
                if (referenceImages[target].some(item => item.fileKey === key)) return;
                const invalid = !file.type.startsWith('image/') || file.size > 20 * 1024 * 1024;
                const item = reactive({ id: `${Date.now()}-${Math.random()}`, source: 'local',
                    name: file.name, file, fileKey: key, status: invalid ? 'error' : 'loading',
                    error: invalid ? '请选择不超过 20 MB 的图片' : '',
                    localPreview: invalid ? null : URL.createObjectURL(file) });
                referenceImages[target].push(item);
                if (!invalid) importReference(target, item);
            });
        };

        const addReferenceUrls = (target, text) => {
            String(text || '').split(/\r?\n/).map(url => url.trim()).filter(Boolean).forEach(url => {
                if (referenceImages[target].some(item => item.sourceUrl === url || item.url === url)) return;
                const item = reactive({ id: `${Date.now()}-${Math.random()}`, source: 'url',
                    name: url.split('/').pop()?.split('?')[0] || 'URL 图片', sourceUrl: url, status: 'loading' });
                referenceImages[target].push(item);
                importReference(target, item);
            });
        };

        const removeReference = (target, id) => {
            const item = referenceImages[target].find(item => item.id === id);
            referenceControllers.get(id)?.abort();
            if (item?.localPreview) URL.revokeObjectURL(item.localPreview);
            referenceImages[target] = referenceImages[target].filter(item => item.id !== id);
            syncReferenceUrls(target);
        };

        const validateReferenceImages = (target) => {
            if (referenceImages[target].some(item => item.status === 'loading')) {
                throw new Error('参考图片正在上传或下载，请等待完成后再生成。');
            }
            if (referenceImages[target].some(item => item.status !== 'ready')) {
                throw new Error('有参考图片导入失败，请重试或移除后再生成。');
            }
        };

        onMounted(() => {
            window.addEventListener('mt:chat-image-attached', onChatImageAttached);
        });

        onBeforeUnmount(() => {
            window.removeEventListener('mt:chat-image-attached', onChatImageAttached);
            referenceControllers.forEach(controller => controller.abort());
            Object.values(referenceImages).flat().forEach(item => {
                if (item.localPreview) URL.revokeObjectURL(item.localPreview);
            });
            ['startFrame', 'endFrame'].forEach(role => revokeFramePreview(frameSlot(role)));
        });

        const createPlaceholder = (item) => {
            submissionError.value = '';
            const startedAtMs = Date.now();
            const result = {
                id: `${Date.now()}-${Math.random().toString(16).slice(2)}`,
                taskId: null,
                status: 'starting',
                url: null,
                error: null,
                logs: [],
                createdAt: new Date().toLocaleString(),
                startedAtMs,
                finishedAtMs: null,
                ...item,
            };
            trackedTasks.set(result.id, result);
            if (galleryFilter.value === 'all' && currentPage.value === 1) results.value.unshift(result);
            currentResult.value = result;
            currentLogs.value = result.logs;
            return result;
        };

        const updateResult = (id, patch) => {
            const item = trackedTasks.get(id) || results.value.find(result => result.id === id);
            if (!item) return null;
            Object.assign(item, patch);
            const visible = results.value.find(result => result.id === id || result.taskId === item.taskId);
            if (visible && visible !== item) Object.assign(visible, patch);
            if (currentResult.value?.id === id) {
                currentResult.value = item;
                currentLogs.value = item.logs || [];
                scrollLogs();
            }
            return item;
        };

        const touches = new Map();
        let swipeStart = null;
        const previewItems = computed(() => paginatedResults.value.filter(item =>
            item.status === 'completed' && item.url && ['image', 'video'].includes(item.type)));
        const previewIndex = computed(() => previewItems.value.findIndex(item => item.id === selectedResult.value?.id));
        const previewLoading = ref(false);
        const previewNotice = ref('');
        const canNavigate = direction => {
            const i = previewIndex.value;
            return i >= 0 && !previewLoading.value && (direction < 0 ? i > 0 :
                i + 1 < previewItems.value.length || currentPage.value < totalPages.value);
        };
        const navigatePreview = async direction => {
            if (!canNavigate(direction)) return;
            const origin = selectedResult.value;
            previewNotice.value = '';
            try {
                while (direction > 0 && previewIndex.value + 1 >= previewItems.value.length && currentPage.value < totalPages.value) {
                    previewLoading.value = true;
                    const page = currentPage.value;
                    if (galleryLoading.value) {
                        await new Promise(resolve => {
                            const stop = watch(galleryLoading, loading => {
                                if (!loading) { stop(); resolve(); }
                            });
                        });
                    } else await nextPage();
                    if (selectedResult.value !== origin || previewIndex.value < 0) return;
                    if (galleryError.value) {
                        previewNotice.value = '加载失败，请重试';
                        return;
                    }
                    if (page === currentPage.value && !galleryLoading.value) break;
                }
                const target = previewItems.value[previewIndex.value + direction];
                if (target && selectedResult.value === origin) openPreview(target);
            } finally {
                previewLoading.value = false;
            }
        };
        const beginSwipe = event => {
            swipeStart = null;
            if (event.touches.length !== 1 || previewImageScale.value > 1 || previewIndex.value < 0) return;
            const touch = event.touches[0];
            const video = event.target.closest('video');
            if (video && touch.clientY > video.getBoundingClientRect().bottom - 64) return;
            swipeStart = { x: touch.clientX, y: touch.clientY, id: touch.identifier };
        };
        const finishSwipe = event => {
            const start = swipeStart;
            swipeStart = null;
            if (!start || event.type === 'touchcancel' || event.touches.length || previewImageScale.value > 1) return;
            const touch = event.changedTouches[0];
            if (touch.identifier !== start.id) return;
            const dx = touch.clientX - start.x;
            if (Math.abs(dx) >= 48 && Math.abs(dx) > 1.5 * Math.abs(touch.clientY - start.y)) {
                navigatePreview(dx < 0 ? 1 : -1);
            }
        };
        const resetPreviewImageTransform = () => {
            swipeStart = null;
            previewNotice.value = '';
            touches.clear();
            previewImageScale.value = 1;
            previewImagePan.x = 0;
            previewImagePan.y = 0;
            previewImageDrag.active = false;
            previewImageDrag.pointerId = null;
            previewImageTransformOrigin.value = 'center center';
        };

        const openPreview = async (item) => {
            currentResult.value = item;
            currentLogs.value = item.logs || [];
            resetPreviewImageTransform();
            if ((item.status === 'completed' && item.url) || item.status === 'error' || item.status === 'failed') {
                selectedResult.value = item;
            }
            scrollLogs();
            if (item.taskId) {
                try {
                    const res = await fetch(`/api/task/${encodeURIComponent(item.taskId)}?detail=true`);
                    const data = await res.json();
                    if (!res.ok) throw new Error(data.message || '任务详情查询失败');
                    updateResult(item.id, {
                        requestPayload: data.request_payload,
                        raw: data.raw,
                        logs: data.logs || item.logs,
                    });
                } catch (error) {
                    console.error('加载任务详情失败', error);
                }
            }
        };

        const onPreviewImageWheel = (event) => {
            if (selectedResult.value?.type !== 'image') return;
            const imageEl = event.currentTarget.querySelector('img');
            if (imageEl) {
                const rect = imageEl.getBoundingClientRect();
                const x = rect.width ? ((event.clientX - rect.left) / rect.width) * 100 : 50;
                const y = rect.height ? ((event.clientY - rect.top) / rect.height) * 100 : 50;
                previewImageTransformOrigin.value = `${Math.min(100, Math.max(0, x))}% ${Math.min(100, Math.max(0, y))}%`;
            }
            const factor = event.deltaY < 0 ? 1.12 : 1 / 1.12;
            const nextScale = previewImageScale.value * factor;
            previewImageScale.value = Math.round(Math.min(5, Math.max(0.5, nextScale)) * 100) / 100;
            if (previewImageScale.value <= 1) {
                previewImagePan.x = 0;
                previewImagePan.y = 0;
                previewImageDrag.active = false;
                previewImageDrag.pointerId = null;
            }
        };

        const startPreviewImageDrag = (event) => {
            if (event.pointerType === 'touch') {
                event.preventDefault();
                touches.set(event.pointerId, { x: event.clientX, y: event.clientY });
                event.currentTarget.setPointerCapture?.(event.pointerId);
                return;
            }
            if (selectedResult.value?.type !== 'image' || previewImageScale.value <= 1) return;
            event.preventDefault();
            previewImageDrag.active = true;
            previewImageDrag.pointerId = event.pointerId;
            previewImageDrag.startX = event.clientX;
            previewImageDrag.startY = event.clientY;
            previewImageDrag.startPanX = previewImagePan.x;
            previewImageDrag.startPanY = previewImagePan.y;
            event.currentTarget.setPointerCapture?.(event.pointerId);
        };

        const movePreviewImageDrag = (event) => {
            if (touches.has(event.pointerId)) {
                const previous = touches.get(event.pointerId);
                const other = [...touches.values()].find(point => point !== previous);
                const x = event.clientX, y = event.clientY;
                touches.set(event.pointerId, { x, y });
                const img = event.currentTarget.querySelector('img');
                if (!img || touches.size > 2) return;
                const box = event.currentTarget.getBoundingClientRect();
                const before = previewImageScale.value;
                let scale = before, dx = x - previous.x, dy = y - previous.y;
                if (other) {
                    const distance = Math.hypot(previous.x - other.x, previous.y - other.y);
                    if (distance < 1) return;
                    scale = Math.max(1, Math.min(5, before * Math.hypot(x - other.x, y - other.y) / distance));
                    const cx = (previous.x + other.x - box.width) / 2 - box.left;
                    const cy = (previous.y + other.y - box.height) / 2 - box.top;
                    dx = dx / 2 + (cx - previewImagePan.x) * (1 - scale / before);
                    dy = dy / 2 + (cy - previewImagePan.y) * (1 - scale / before);
                }
                const clamp = (value, extra) => Math.sign(value) * Math.min(Math.abs(value), Math.max(0, extra / 2));
                previewImageTransformOrigin.value = 'center center';
                previewImageScale.value = scale;
                previewImagePan.x = clamp(previewImagePan.x + dx, img.offsetWidth * scale - box.width);
                previewImagePan.y = clamp(previewImagePan.y + dy, img.offsetHeight * scale - box.height);
                return;
            }
            if (!previewImageDrag.active || previewImageDrag.pointerId !== event.pointerId) return;
            event.preventDefault();
            previewImagePan.x = previewImageDrag.startPanX + event.clientX - previewImageDrag.startX;
            previewImagePan.y = previewImageDrag.startPanY + event.clientY - previewImageDrag.startY;
        };

        const endPreviewImageDrag = (event) => {
            if (touches.delete(event.pointerId)) return;
            if (!previewImageDrag.active || previewImageDrag.pointerId !== event.pointerId) return;
            event.currentTarget.releasePointerCapture?.(event.pointerId);
            previewImageDrag.active = false;
            previewImageDrag.pointerId = null;
        };

        const formatJson = (value) => {
            if (!value) return '';
            try {
                return JSON.stringify(value, null, 2);
            } catch (_) {
                return String(value);
            }
        };

        const formatTaskDuration = (item) => {
            if (!item || item.status !== 'completed') return '';
            if (item.durationSeconds !== null && item.durationSeconds !== undefined) {
                return `${Number(item.durationSeconds) || 0}s`;
            }
            if (!item.startedAtMs || !item.finishedAtMs) return '';
            const seconds = Math.max(0, Math.round((item.finishedAtMs - item.startedAtMs) / 1000));
            return `${seconds}s`;
        };

        const closePreview = () => {
            selectedResult.value = null;
            resetPreviewImageTransform();
        };

        const toggleLogs = () => {
            if (mobile.value) mobilePage.value = 'gallery';
            showLogs.value = !showLogs.value;
            if (showLogs.value) scrollLogs();
        };

        const closeLogs = () => {
            showLogs.value = false;
        };

        const nextPage = async () => {
            if (galleryLoading.value || currentPage.value >= totalPages.value) return;
            await loadPersistedTasks(currentPage.value + 1, true);
        };

        const runImageTask = async () => {
            const meta = imageSupportsQuality.value
                ? `${image.size} · ${image.aspectRatio} · ${image.quality || 'medium'}`
                : `${image.size} · ${image.aspectRatio}`;
            const placeholder = createPlaceholder({
                type: 'image',
                model: image.model,
                prompt: image.prompt,
                meta,
                logs: [
                    `[系统] 图片任务已加入队列。`,
                    `[配置] 模型：${image.model} | ${meta}`,
                ],
            });
            if (referenceImages.image.length) {
                placeholder.logs.push(`[输入] 已附加 ${referenceImages.image.length} 张参考图。`);
            }
            currentLogs.value = placeholder.logs;

            try {
                validateReferenceImages('image');
                const limit = currentImageCapability.value.maxRefs;
                if (limit && referenceImages.image.length > limit) {
                    throw new Error(`当前模型最多支持 ${limit} 张参考图。`);
                }
                const payload = new FormData();
                appendCommonTaskFields(payload, image, resolveImageApiKey(image.model));
                payload.append('image_size', image.size);
                if (imageSupportsQuality.value) {
                    payload.append('quality', image.quality || 'medium');
                }

                const res = await fetch('/api/image', { method: 'POST', body: payload });
                const data = await res.json();
                if (!res.ok) throw new Error(data.message || data.detail || '图片任务启动失败');

                updateResult(placeholder.id, {
                    taskId: data.internal_task_id,
                    status: 'running',
                    logs: [...placeholder.logs, `[系统] 后端已接收任务：${data.internal_task_id}。`],
                });
                pollTask(data.internal_task_id, placeholder.id);
                showSubmittedTask();
                await loadPersistedTasks();
            } catch (err) {
                updateResult(placeholder.id, {
                    status: 'error',
                    error: err.message,
                    logs: [...placeholder.logs, `[错误] ${err.message}`],
                });
                submissionError.value = err.message;
                trackedTasks.delete(placeholder.id);
                console.error(err);
            } finally {
                isSubmitting.value = false;
            }
        };

        const runVideoTask = async () => {
            normalizeVideoSettings();
            const cap = currentVideoCapability.value;
            const variant = currentVideoVariant.value;
            const metaParts = [];
            if (variant) metaParts.push(variant.key);
            if (videoDurationOptions.value.length && video.duration) metaParts.push(`${video.duration}s`);
            if (videoRatioOptions.value.length && video.aspectRatio) metaParts.push(video.aspectRatio);
            if (videoResolutionOptions.value.length && video.resolution) metaParts.push(video.resolution);
            if (Number(video.count) > 1) metaParts.push(`x${video.count}`);
            const meta = metaParts.join(' · ') || '自动参数';
            const placeholder = createPlaceholder({
                type: 'video',
                model: video.model,
                prompt: video.prompt,
                meta,
                logs: [
                    `[系统] 视频任务已加入队列。`,
                    `[配置] 模型：${video.model} | 模式：${variant ? variant.key : '自动'} | ${meta}`,
                ],
            });
            if (videoRoleAllowed('ref') && referenceImages.video.length) {
                placeholder.logs.push(`[输入] 已附加 ${referenceImages.video.length} 张参考图。`);
            }
            if (videoRoleAllowed('videoRef') && (String(video.videoUrls || '').trim() || videoReferenceFiles.value.length)) {
                placeholder.logs.push(`[输入] 已附加参考视频链接/文件 ${countReferenceUrls(video.videoUrls) + videoReferenceFiles.value.length} 个。`);
            }
            if (videoRoleAllowed('audioRef') && (String(video.audioUrls || '').trim() || audioReferenceFiles.value.length)) {
                placeholder.logs.push(`[输入] 已附加参考音频链接/文件 ${countReferenceUrls(video.audioUrls) + audioReferenceFiles.value.length} 个。`);
            }
            ['startFrame', 'endFrame'].forEach(role => {
                const slot = frameSlot(role);
                if (!slot || !videoRoleAllowed(role) || !frameHasValue(role)) return;
                if (slot.file) placeholder.logs.push(`[输入] ${FRAME_ROLE_LABELS[role]}：本地文件 ${slot.name || slot.file.name}。`);
                else placeholder.logs.push(`[输入] ${FRAME_ROLE_LABELS[role]}：${slot.source === 'gallery' ? '画廊图片' : 'URL'} ${String(slot.url || '').trim()}`);
            });
            currentLogs.value = placeholder.logs;

            try {
                const promptText = String(video.prompt || '').trim();
                if (cap.promptPolicy === 'required' && !promptText) {
                    throw new Error('当前模型必须填写提示词。');
                }
                if (cap.promptMaxChars && promptText.length > cap.promptMaxChars) {
                    throw new Error(`提示词过长，当前模型最多 ${cap.promptMaxChars} 个字符。`);
                }
                if (videoRoleAllowed('ref')) {
                    validateReferenceImages('video');
                    const maxImages = videoRoleMax('ref');
                    if (maxImages && videoReferenceCount.value > maxImages) {
                        throw new Error(`当前模式最多支持 ${maxImages} 张参考图。`);
                    }
                }
                const videoUrlCount = countReferenceUrls(video.videoUrls) + videoReferenceFiles.value.length;
                if (videoRoleAllowed('videoRef')) {
                    const maxVideos = videoRoleMax('videoRef');
                    if (maxVideos && videoUrlCount > maxVideos) {
                        throw new Error(`当前模式最多支持 ${maxVideos} 个参考视频。`);
                    }
                }
                const audioUrlCount = countReferenceUrls(video.audioUrls) + audioReferenceFiles.value.length;
                if (videoRoleAllowed('audioRef')) {
                    const maxAudios = videoRoleMax('audioRef');
                    if (maxAudios && audioUrlCount > maxAudios) {
                        throw new Error(`当前模式最多支持 ${maxAudios} 个参考音频。`);
                    }
                }
                ['startFrame', 'endFrame'].forEach(role => {
                    if (!videoRoleAllowed(role)) return;
                    const slot = frameSlot(role);
                    if (!slot) return;
                    if (slot.error) throw new Error(`${FRAME_ROLE_LABELS[role]}：${slot.error}`);
                    const url = String(slot.url || '').trim();
                    if (!slot.file && url && !/^https?:\/\//i.test(url)) {
                        throw new Error(`${FRAME_ROLE_LABELS[role]}必须是完整的 HTTP(S) 图片地址，请填写 URL、上传本地图片或从画廊拖入。`);
                    }
                });
                const hasStart = frameHasValue('startFrame');
                const hasEnd = frameHasValue('endFrame');
                const hasSource = Boolean(String(video.sourceVideo || '').trim() || video.sourceVideoFile);
                const hasImage = videoRoleAllowed('ref') && videoReferenceCount.value > 0;
                const hasVideoRef = videoRoleAllowed('videoRef') && videoUrlCount > 0;
                const hasAudioRef = videoRoleAllowed('audioRef') && audioUrlCount > 0;
                if (variant) {
                    const provided = {
                        startFrame: hasStart, endFrame: hasEnd, ref: hasImage,
                        videoRef: hasVideoRef, audioRef: hasAudioRef, sourceVideo: hasSource,
                    };
                    const missing = (variant.required || []).filter(role => !provided[role]);
                    if (missing.length) {
                        throw new Error(`当前模式 ${variant.key} 需要提供：${missing.join('、')}。`);
                    }
                }
                const payload = new FormData();
                appendCommonTaskFields(payload, video, resolveVideoApiKey(video.model), { includeAspectRatio: false });
                if (video.variant) payload.append('variant', video.variant);
                if (videoRatioOptions.value.length && video.aspectRatio) payload.append('aspect_ratio', video.aspectRatio);
                if (videoResolutionOptions.value.length && video.resolution) payload.append('resolution', video.resolution);
                if (videoDurationOptions.value.length && video.duration) payload.append('duration', video.duration);
                payload.append('count', String(video.count || 1));
                if (videoSoundEnabled.value) payload.append('generate_audio', videoGenerateAudio.value ? 'true' : 'false');
                if (videoNegativePromptEnabled.value) payload.append('negative_prompt', video.negativePrompt || '');
                payload.append('prompt_enhance', video.promptEnhance ? 'true' : 'false');
                if (videoRoleAllowed('startFrame')) {
                    appendVideoFrameField(payload, 'startFrame', 'start_frame', 'start_frame_file');
                }
                if (videoRoleAllowed('endFrame')) {
                    appendVideoFrameField(payload, 'endFrame', 'end_frame', 'end_frame_file');
                }
                if (videoRoleAllowed('sourceVideo')) {
                    if (video.sourceVideoFile) payload.append('source_video_file', video.sourceVideoFile);
                    else if (String(video.sourceVideo || '').trim()) payload.append('source_video', String(video.sourceVideo).trim());
                }
                if (videoRoleAllowed('videoRef')) {
                    String(video.videoUrls || '').split(/\r?\n/).map(s => s.trim()).filter(Boolean).forEach(url => payload.append('video_url', url));
                    videoReferenceFiles.value.forEach(file => payload.append('video_file', file));
                }
                if (videoRoleAllowed('audioRef')) {
                    String(video.audioUrls || '').split(/\r?\n/).map(s => s.trim()).filter(Boolean).forEach(url => payload.append('audio_url', url));
                    audioReferenceFiles.value.forEach(file => payload.append('audio_file', file));
                }

                const res = await fetch('/api/video', { method: 'POST', body: payload });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || data.message || '视频任务启动失败');

                updateResult(placeholder.id, {
                    taskId: data.internal_task_id,
                    status: 'running',
                    logs: [...placeholder.logs, `[系统] 后端已接收任务：${data.internal_task_id}。`],
                });
                pollTask(data.internal_task_id, placeholder.id);
                showSubmittedTask();
                await loadPersistedTasks();
            } catch (err) {
                updateResult(placeholder.id, {
                    status: 'error',
                    error: err.message,
                    logs: [...placeholder.logs, `[错误] ${err.message}`],
                });
                submissionError.value = err.message;
                trackedTasks.delete(placeholder.id);
                console.error(err);
            } finally {
                isSubmitting.value = false;
            }
        };

        const endTaskTracking = async (item) => {
            const taskId = item.taskId || (item.status !== 'starting' ? item.id : null);
            if (!taskId || endingTasks.has(taskId)) return;
            endingTasks.add(taskId);
            taskActionError.value = '';
            const resultId = item.id;
            try {
                const res = await fetch(`/api/task/${encodeURIComponent(taskId)}/end-tracking`, { method: 'POST' });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || data.message || '结束跟踪失败');
                clearInterval(activePolls.get(taskId));
                activePolls.delete(taskId);
                updateResult(resultId, data.task);
                trackedTasks.delete(resultId);
                await loadPersistedTasks();
            } catch (error) {
                taskActionError.value = error.message || '结束跟踪失败，请重试';
            } finally {
                endingTasks.delete(taskId);
            }
        };

        const pollTask = (taskId, resultId) => {
            if (activePolls.has(taskId)) return;
            let polling = false;
            const pollInterval = setInterval(async () => {
                if (polling) return;
                polling = true;
                try {
                    const res = await fetch(`/api/task/${taskId}`);
                    const data = await res.json();
                    // An in-flight response must not resurrect a manually ended task.
                    if (activePolls.get(taskId) !== pollInterval) return;
                    if (res.status === 404) {
                        clearInterval(pollInterval);
                        activePolls.delete(taskId);
                        trackedTasks.delete(resultId);
                        results.value = results.value.filter(item => item.id !== resultId && item.taskId !== taskId);
                        await loadPersistedTasks();
                        return;
                    }
                    if (!res.ok) throw new Error(data.message || '任务状态查询失败');

                    const item = trackedTasks.get(resultId) || results.value.find(result => result.id === resultId);
                    if (!item) {
                        clearInterval(pollInterval);
                        activePolls.delete(taskId);
                        return;
                    }

                    const logs = data.logs?.length ? data.logs : item.logs;
                    const patch = {
                        status: data.status || item.status,
                        logs,
                        error: data.error || item.error,
                        apiTaskId: data.api_task_id || item.apiTaskId,
                        requestPayload: data.request_payload || item.requestPayload,
                        raw: data.raw || item.raw,
                        thumbnailUrl: data.thumbnailUrl || data.thumbnail_url || data.asset?.thumbnailUrl || data.asset?.thumbnail_url || item.thumbnailUrl,
                        thumbnail_url: data.thumbnail_url || data.thumbnailUrl || data.asset?.thumbnail_url || data.asset?.thumbnailUrl || item.thumbnail_url,
                        durationSeconds: data.durationSeconds ?? data.duration_seconds ?? item.durationSeconds,
                    };

                    if (data.status === 'completed') {
                        patch.url = data.asset?.url || (item.type === 'image' ? data.image_url : data.media_url);
                        patch.filename = data.asset?.filename || item.filename;
                        patch.remote_url = data.asset?.remote_url || data.remote_url || item.remote_url;
                        patch.createdAt = data.asset?.createdAt || item.createdAt;
                    }

                    if (data.status === 'completed' || data.status === 'failed' || data.status === 'error') {
                        patch.finishedAtMs = item.finishedAtMs || Date.now();
                    }

                    updateResult(resultId, patch);

                    if (data.status === 'completed' || data.status === 'failed' || data.status === 'error') {
                        clearInterval(pollInterval);
                        activePolls.delete(taskId);
                        const finalItem = item;
                        if (finalItem && finalItem.status === 'completed') {
                            finalItem.logs = [...(finalItem.logs || []), `[系统] ${finalItem.type === 'image' ? '图片' : '视频'}已完成。`];
                        }
                        if (finalItem && finalItem.status !== 'completed' && !finalItem.error) {
                            finalItem.error = '任务失败。';
                        }
                        if (currentResult.value?.id === resultId) {
                            currentLogs.value = finalItem?.logs || [];
                            scrollLogs();
                        }
                        trackedTasks.delete(resultId);
                        await loadPersistedTasks();
                    }
                } catch (e) {
                    console.error('轮询失败', e);
                } finally {
                    polling = false;
                }
            }, 2000);
            activePolls.set(taskId, pollInterval);
        };

        return {
            tab, isLoading, isSubmitting,
            loadPersistedTasks,
            mobile, mobilePage, mobileEntries, switchPage, galleryScroll, chatPanel, advanced, sendPreviewToChat,
            authSettings, systemSettings,
            config, image, video,
            imageModelOptions, videoModelOptions, currentImageCapability, imageAspectRatios, imageSizeOptions, imageSupportsQuality, imageQualityOptions, imageQualityLabels: IMAGE_QUALITY_LABELS,
            currentVideoCapability, currentVideoVariant, videoVariantOptions, videoRatioOptions, videoResolutionOptions, videoDurationOptions, videoCountOptions,
            videoSoundEnabled, videoNegativePromptEnabled, videoPromptPolicy, videoGenerateAudio, videoRoleAllowed, videoRoleMax, videoRefDurationHint,
            onVideoFileChange, clearVideoFile,
            videoFrames, onVideoFrameDrop, onVideoFrameFilePick, setVideoFrameUrl, clearVideoFrame,
            videoReferenceFiles, audioReferenceFiles,
            imageReferenceCount, videoReferenceCount, videoUrlReferenceCount, audioUrlReferenceCount, totalVideoMediaReferenceCount,
            onVideoReferenceFilesChange, onAudioReferenceFilesChange,
            removeVideoReferenceFile, removeAudioReferenceFile,
            onResultDragStart, onReferenceDrop,
            previewDragOut, onPreviewImageDragStart, onPreviewImageDragEnd, previewImageScale,
            referenceImages, addReferenceFiles, addReferenceUrls, removeReference, importReference,
            results, paginatedResults, currentPage, totalPages, totalItems, galleryFilter, galleryFilters, galleryLoading, galleryError, galleryEmptyText, submissionError, taskActionError, endingTasks, endTaskTracking, isActiveTask, selectedResult, previewImageStyle, showLogs, showSystemConfig,
            openPreview, closePreview, toggleLogs, closeLogs, openSystemConfig, closeSystemConfig, saveSystemConfig, refreshTaskList, setGalleryFilter,
            beginSwipe, finishSwipe, navigatePreview, canNavigate, previewIndex, previewLoading, previewNotice,
            onPreviewImageWheel, startPreviewImageDrag, movePreviewImageDrag, endPreviewImageDrag,
            logout, updateAuth,
            nextPage, waterfall, galleryGrid, visibleCards, updateWindow, measureFallback,
            submitTask,
            currentLogs, currentResult, formatJson, formatTaskDuration
        };
    }
});

app.component('reference-images', {
    props: ['items', 'limit'],
    emits: ['files', 'urls', 'drop', 'remove', 'retry'],
    setup(props, { emit }) {
        const draft = ref('');
        const preview = ref(null);
        const selectFiles = (event) => {
            emit('files', Array.from(event.target.files || []));
            event.target.value = '';
        };
        const importUrls = () => {
            if (!draft.value.trim()) return;
            emit('urls', draft.value);
            draft.value = '';
        };
        return { draft, preview, selectFiles, importUrls };
    },
    template: `
        <section class="space-y-2" aria-label="参考图片">
            <div class="flex items-center justify-between text-xs">
                <span class="font-medium text-gray-300">参考图</span>
                <span class="text-indigo-300">{{ items.length }}{{ limit ? ' / ' + limit : '' }} 张</span>
            </div>
            <div v-if="items.length" class="grid grid-cols-3 gap-2">
                <div v-for="item in items" :key="item.id" class="relative rounded-lg border border-white/10 bg-black/20 overflow-hidden">
                    <button type="button" class="relative block aspect-square w-full overflow-hidden" :disabled="!item.thumbnailUrl && !item.localPreview" @click="preview = item" :aria-label="'预览 ' + item.name">
                        <img v-if="item.thumbnailUrl || item.localPreview" :src="item.thumbnailUrl || item.localPreview" class="h-full w-full object-cover" :alt="item.name">
                        <span v-else class="text-xs text-gray-500">图片</span>
                        <span v-if="item.status === 'loading'" class="absolute inset-0 flex items-center justify-center bg-black/60 text-xs text-indigo-200">{{ item.source === 'local' ? '上传中…' : '下载中…' }}</span>
                        <span v-if="item.status === 'error'" class="absolute inset-0 flex items-center justify-center bg-red-950/80 text-xs text-red-200">导入失败</span>
                    </button>
                    <button type="button" @click.stop="$emit('remove', item.id)" class="absolute right-1 top-1 flex h-6 w-6 items-center justify-center rounded-full bg-black/75 text-white hover:bg-red-600" :aria-label="'移除 ' + item.name" title="取消参考">×</button>
                    <div class="p-1.5">
                        <p class="truncate text-[10px] text-gray-300" :title="item.name">{{ item.name }}</p>
                        <p class="text-[10px] text-gray-500">{{ item.source === 'local' ? '本地图片' : item.source === 'gallery' ? '画廊图片' : 'URL 图片' }}</p>
                        <template v-if="item.status === 'error'">
                            <p class="break-words text-[10px] text-red-300">{{ item.error }}</p>
                            <button type="button" @click="$emit('retry', item)" class="mt-1 text-xs text-indigo-300 hover:text-white">重试</button>
                        </template>
                    </div>
                </div>
            </div>
            <label class="block cursor-pointer rounded-xl border border-dashed border-white/15 bg-white/[0.03] p-3 text-center transition hover:border-indigo-400/70" @dragover.prevent @drop.prevent="$emit('drop', $event)">
                <input type="file" class="hidden" multiple accept="image/jpeg,image/png,image/webp,image/gif" @change="selectFiles">
                <span class="text-xs text-gray-300">＋ 添加图片 / 拖入本地或画廊图片</span>
                <span class="mt-1 block text-[10px] text-gray-500">每张不超过 20 MB</span>
            </label>
            <textarea v-model="draft" class="glass-input text-xs resize-none" rows="2" aria-label="参考图片 URL" placeholder="粘贴图片 URL，每行一个"></textarea>
            <button type="button" @click="importUrls" :disabled="!draft.trim()" class="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-indigo-200 disabled:opacity-40">导入 URL</button>
            <Teleport to="body">
                <div v-if="preview" class="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 p-8" @click.self="preview = null" @keydown.esc="preview = null">
                    <button type="button" @click="preview = null" class="absolute right-5 top-4 rounded-full bg-black/75 px-3 py-1 text-2xl text-white" aria-label="关闭参考图预览">×</button>
                    <img :src="preview.url || preview.localPreview || preview.thumbnailUrl" :alt="preview.name" class="max-h-[85vh] max-w-full object-contain">
                </div>
            </Teleport>
        </section>
    `,
});

// 首帧 / 尾帧单选槽位：拖拽 / 预览 / 点击上传 / URL 输入（交互对齐 reference-images）
app.component('video-frame-slot', {
    props: {
        frame: { type: Object, required: true },
        label: { type: String, default: '' },
        short: { type: String, default: '图片' },
    },
    emits: ['drop', 'pick', 'url', 'clear'],
    setup(props, { emit }) {
        const dragOver = ref(false);
        const imageFailed = ref(false);
        const previewSrc = computed(() => String(props.frame.localPreview || props.frame.thumbnailUrl || props.frame.url || '').trim());
        const fileInputKey = ref(0);
        watch(previewSrc, () => { imageFailed.value = false; });
        const sourceLabel = computed(() => ({ local: '本地文件', gallery: '画廊图片', url: 'URL 图片' }[props.frame.source] || ''));
        const onDragEnter = (event) => {
            if (event.dataTransfer && event.dataTransfer.types && event.dataTransfer.types.length) dragOver.value = true;
        };
        const onDragOver = () => { dragOver.value = true; };
        const onDragLeave = (event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) dragOver.value = false;
        };
        const onDrop = (event) => {
            dragOver.value = false;
            emit('drop', event);
        };
        const onFileChange = (event) => {
            const file = (event.target.files || [])[0] || null;
            event.target.value = '';
            fileInputKey.value += 1;
            if (file) emit('pick', file);
        };
        const onUrlInput = (event) => emit('url', event.target.value);
        return {
            dragOver, imageFailed, previewSrc, sourceLabel, fileInputKey,
            onDragEnter, onDragOver, onDragLeave, onDrop, onFileChange, onUrlInput,
        };
    },
    template: `
        <section class="min-w-0 flex-1" :aria-label="label">
            <div class="mb-1.5 flex items-center justify-between gap-2 text-xs">
                <span class="font-medium text-gray-400">{{ label }}</span>
                <span v-if="sourceLabel" class="shrink-0 text-[10px] text-indigo-300">{{ sourceLabel }}</span>
            </div>
            <div class="relative overflow-hidden rounded-xl border border-dashed transition duration-200"
                 :class="dragOver ? 'border-indigo-400/80 bg-indigo-500/10 ring-2 ring-indigo-400/30' : (frame.error ? 'border-red-400/50 bg-red-950/20' : 'border-white/15 bg-white/[0.03] hover:border-indigo-400/60')"
                 data-frame-drop
                 @dragenter.prevent="onDragEnter" @dragover.prevent="onDragOver" @dragleave.prevent="onDragLeave" @drop.prevent.stop="onDrop">
                <div v-if="previewSrc && !imageFailed" class="relative h-[96px] w-full bg-black/30">
                    <img :src="previewSrc" class="h-full w-full object-cover" :alt="frame.name || label" draggable="false" @error="imageFailed = true">
                    <div class="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/60 via-transparent to-transparent"></div>
                    <span v-if="dragOver" class="pointer-events-none absolute inset-0 flex items-center justify-center bg-indigo-950/70 text-[11px] font-medium text-indigo-100">松开替换{{ short }}</span>
                    <button type="button" class="absolute right-1.5 top-1.5 flex h-6 w-6 items-center justify-center rounded-full bg-black/70 text-sm leading-none text-white transition hover:bg-red-600" title="清空" aria-label="清空首尾帧图片" @click.stop="$emit('clear')">×</button>
                    <label class="absolute bottom-1.5 right-1.5 cursor-pointer rounded-md border border-white/15 bg-black/60 px-2 py-0.5 text-[10px] text-gray-200 transition hover:bg-black/80">
                        更换
                        <input :key="'pick-' + fileInputKey" type="file" class="hidden" accept="image/*" @change="onFileChange">
                    </label>
                </div>
                <label v-else class="flex h-[96px] w-full cursor-pointer flex-col items-center justify-center gap-1.5 px-2 text-center text-[11px] text-gray-400 transition hover:text-gray-200">
                    <input :key="'pick-' + fileInputKey" type="file" class="hidden" accept="image/*" @change="onFileChange">
                    <svg class="h-5 w-5 text-indigo-300/80" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14M4 6h16a1 1 0 011 1v10a1 1 0 01-1 1H4a1 1 0 01-1-1V7a1 1 0 011-1z"></path></svg>
                    <span class="font-medium">{{ dragOver ? '松开设为' + short : '拖入画廊图片 / 点击上传' }}</span>
                    <span v-if="!dragOver" class="text-[10px] text-gray-500">画廊结果图片可直接拖到这里</span>
                </label>
            </div>
            <input type="text" class="glass-input mt-1.5 !py-1.5 text-xs" :value="frame.url" @input="onUrlInput"
                   @dragover.prevent @drop.prevent.stop="onDrop"
                   :placeholder="short + '图片 URL（可留空，直接拖入或上传）'" :aria-label="short + '图片 URL'">
            <p v-if="frame.error" class="mt-1 text-[10px] leading-relaxed text-red-300">{{ frame.error }}</p>
            <p v-else-if="frame.notice" class="mt-1 text-[10px] leading-relaxed text-amber-300/90">{{ frame.notice }}</p>
            <p v-else-if="frame.name" class="mt-1 truncate text-[10px] text-gray-500" :title="frame.name">{{ frame.name }}</p>
        </section>
    `,
});

// deep-chat 是原生 Web Component，不需要 Vue 解析；右侧对话栏由 chat.js 注册
app.config.compilerOptions.isCustomElement = (tag) => tag === 'deep-chat';
if (window.MediaTesterChat) app.component('chat-panel', window.MediaTesterChat);

app.mount('#app');
