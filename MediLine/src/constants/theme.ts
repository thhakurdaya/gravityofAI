import { Platform, TextStyle, ViewStyle } from 'react-native';

export const Colors = {
  bg: '#F6F4EE',
  bgDeep: '#EFEBE1',
  surface: '#FFFFFF',
  surfaceMuted: '#FBFAF6',
  ink: '#14231F',
  inkSoft: '#34443F',
  inkMuted: '#697771',
  inkFaint: '#98A39E',
  border: '#E7E3D8',
  borderStrong: '#D8D3C5',
  primary: '#0E6B5C',
  primaryDark: '#0A4A40',
  primaryDeep: '#0A3B34',
  primarySoft: '#E3F1EC',
  primarySoftStrong: '#CDE6DE',
  accent: '#DD7A52',
  accentSoft: '#FBEADF',
  accentInk: '#9A4524',
  gold: '#C9963C',
  goldSoft: '#FAF0DA',
  goldInk: '#7D5A1B',
  success: '#2D7B5B',
  successSoft: '#E4F3EA',
  warning: '#B0731E',
  warningSoft: '#FBF1DF',
  danger: '#BC433C',
  dangerSoft: '#FBE8E5',
  info: '#3B6E9E',
  infoSoft: '#E8F0F8',
  lilac: '#6F5DA8',
  lilacSoft: '#EEEAF8',
  white: '#FFFFFF',
  black: '#000000',
  overlay: 'rgba(15, 30, 26, 0.42)',
} as const;

export const Fonts = {
  display: 'Fraunces_600SemiBold',
  displayBold: 'Fraunces_700Bold',
  displayItalic: 'Fraunces_500Medium_Italic',
  regular: 'Manrope_400Regular',
  medium: 'Manrope_500Medium',
  semibold: 'Manrope_600SemiBold',
  bold: 'Manrope_700Bold',
  extraBold: 'Manrope_800ExtraBold',
  mono: Platform.select({
    ios: 'Menlo',
    android: 'monospace',
    default: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
  }) as string,
};

export const Spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 20,
  xxl: 24,
  xxxl: 32,
  huge: 44,
} as const;

export const Radius = {
  sm: 10,
  md: 14,
  lg: 18,
  xl: 22,
  xxl: 28,
  pill: 999,
} as const;

export const Shadows = {
  card: Platform.select<ViewStyle>({
    ios: {
      shadowColor: '#162A24',
      shadowOpacity: 0.06,
      shadowRadius: 16,
      shadowOffset: { width: 0, height: 6 },
    },
    android: { elevation: 2 },
    default: { boxShadow: '0 8px 24px rgba(22, 42, 36, 0.07)' } as ViewStyle,
  }) as ViewStyle,
  floating: Platform.select<ViewStyle>({
    ios: {
      shadowColor: '#0E2B24',
      shadowOpacity: 0.16,
      shadowRadius: 24,
      shadowOffset: { width: 0, height: 10 },
    },
    android: { elevation: 10 },
    default: { boxShadow: '0 12px 34px rgba(14, 43, 36, 0.16)' } as ViewStyle,
  }) as ViewStyle,
};

export const MaxContentWidth = 560;

export const TabBarHeight = 74;

type TextVariant =
  | 'display'
  | 'h1'
  | 'h2'
  | 'h3'
  | 'title'
  | 'body'
  | 'bodyMedium'
  | 'bodySemibold'
  | 'small'
  | 'smallMedium'
  | 'smallSemibold'
  | 'caption'
  | 'label'
  | 'eyebrow'
  | 'mono';

export const TextStyles: Record<TextVariant, TextStyle> = {
  display: {
    fontFamily: Fonts.display,
    fontSize: 34,
    lineHeight: 39,
    letterSpacing: -0.5,
    color: Colors.ink,
  },
  h1: {
    fontFamily: Fonts.display,
    fontSize: 27,
    lineHeight: 32,
    letterSpacing: -0.3,
    color: Colors.ink,
  },
  h2: {
    fontFamily: Fonts.display,
    fontSize: 22,
    lineHeight: 27,
    letterSpacing: -0.2,
    color: Colors.ink,
  },
  h3: {
    fontFamily: Fonts.semibold,
    fontSize: 17,
    lineHeight: 23,
    color: Colors.ink,
  },
  title: {
    fontFamily: Fonts.semibold,
    fontSize: 15,
    lineHeight: 21,
    color: Colors.ink,
  },
  body: {
    fontFamily: Fonts.regular,
    fontSize: 15,
    lineHeight: 23,
    color: Colors.inkSoft,
  },
  bodyMedium: {
    fontFamily: Fonts.medium,
    fontSize: 15,
    lineHeight: 23,
    color: Colors.ink,
  },
  bodySemibold: {
    fontFamily: Fonts.semibold,
    fontSize: 15,
    lineHeight: 22,
    color: Colors.ink,
  },
  small: {
    fontFamily: Fonts.regular,
    fontSize: 13,
    lineHeight: 19,
    color: Colors.inkMuted,
  },
  smallMedium: {
    fontFamily: Fonts.medium,
    fontSize: 13,
    lineHeight: 19,
    color: Colors.inkSoft,
  },
  smallSemibold: {
    fontFamily: Fonts.semibold,
    fontSize: 13,
    lineHeight: 19,
    color: Colors.ink,
  },
  caption: {
    fontFamily: Fonts.medium,
    fontSize: 11.5,
    lineHeight: 16,
    color: Colors.inkMuted,
  },
  label: {
    fontFamily: Fonts.bold,
    fontSize: 12,
    lineHeight: 16,
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    color: Colors.inkMuted,
  },
  eyebrow: {
    fontFamily: Fonts.bold,
    fontSize: 11,
    lineHeight: 15,
    letterSpacing: 1.1,
    textTransform: 'uppercase',
    color: Colors.primary,
  },
  mono: {
    fontFamily: Fonts.mono,
    fontSize: 12,
    lineHeight: 18,
    color: Colors.inkSoft,
  },
};

export type { TextVariant };
