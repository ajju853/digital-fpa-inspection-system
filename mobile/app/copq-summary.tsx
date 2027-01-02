/** COPQ summary (Module 3 stack route, 5 tabs unchanged).
 * Read-only on mobile: cost master / rates configure stays QM web.
 * Honest money: UNPRICED events carry no total and an unpriced period
 * reads "No Data (N events)" — never ₹0. Demo costs are badged.
 * Obsidian/Daylight tokens; lime is the single hero accent only. */
import React, { useCallback, useState } from 'react';
import { Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useApp } from '../src/lib/store';
import { canViewCopq } from '../src/lib/roles';
import { goBackOrHome } from '../src/lib/navigation';
import { useTheme } from '../src/lib/themeContext';
import { Card, ErrorBox, Screen, Skeleton } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  fetchCopqSummary, fmtINR, topDriverBarPct, totalLabel,
  type CopqSummary,
} from '../src/lib/copq';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

function Header() {
  const { t } = useApp();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  return (
    <View style={{
      flexDirection: 'row', alignItems: 'center', gap: 10,
      paddingHorizontal: S.md, paddingTop: insets.top + 8,
      paddingBottom: 6,
    }}>
      <Pressable accessibilityRole="button" accessibilityLabel={t('ui.goBack')}
        hitSlop={6} onPress={() => goBackOrHome(router)}
        style={({ pressed }) => ({
          width: 38, height: 38, borderRadius: 12, flexShrink: 0,
          backgroundColor: C.card, borderWidth: 1,
          borderColor: C.border, alignItems: 'center',
          justifyContent: 'center', opacity: pressed ? 0.8 : 1,
        })}>
        <Icon name="arrowLeft" size={18} color={C.text} />
      </Pressable>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text accessibilityRole="header" numberOfLines={1}
          ellipsizeMode="tail" style={{
            color: C.text, fontFamily: FONT.heading, ...text(19, 24),
            letterSpacing: -0.35,
          }}>{t('copq.title')}</Text>
        <Text numberOfLines={1} ellipsizeMode="tail" style={{
          color: C.muted, ...text(10.5, 14),
        }}>{t('copq.subtitle')}</Text>
      </View>
      <View accessible accessibilityLabel={t('copq.viewOnlyA11y')}
        style={{
          flexDirection: 'row', alignItems: 'center', gap: 5,
          flexShrink: 0, borderRadius: 999, borderWidth: 1,
          borderColor: C.border, backgroundColor: C.surfaceMuted,
          paddingHorizontal: 10, paddingVertical: 5,
        }}>
        <Icon name="eye" size={13} color={C.muted} />
        <Text numberOfLines={1} style={{
          color: C.muted, fontFamily: FONT.mono, letterSpacing: 0.8,
          ...text(10.5, 14),
        }}>{t('copq.viewPill')}</Text>
      </View>
    </View>
  );
}

export default function CopqSummaryScreen() {
  const { user, t } = useApp();
  useTheme();
  const insets = useSafeAreaInsets();
  const allowed = canViewCopq(user);
  const [summary, setSummary] = useState<CopqSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async (refresh = false) => {
    if (!allowed) { setLoading(false); return; }
    if (refresh) setRefreshing(true);
    try {
      setSummary(await fetchCopqSummary('30d'));
      setError('');
    } catch (e) {
      setError(safeErrorMessage(e));
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [allowed]);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  const noData = (count: number) => t('copq.noData', { count });
  const scrap = summary?.by_category.SCRAP;
  const rework = summary?.by_category.REWORK;
  const driver = summary?.top_driver ?? null;

  return (
    <Screen>
      <Header />
      <ScrollView
        refreshControl={(
          <RefreshControl refreshing={refreshing}
            onRefresh={() => load(true)} tintColor={C.muted} />
        )}
        contentContainerStyle={{
          paddingHorizontal: S.md, paddingTop: S.sm,
          paddingBottom: insets.bottom + 24, gap: S.sm,
        }}>
        {!allowed ? (
          <Card style={{ backgroundColor: C.card, borderColor: C.border }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading, ...text(16, 21) }}>
              {t('copq.noAccess')}
            </Text>
          </Card>
        ) : loading && !summary ? (
          <>
            <Skeleton height={120} />
            <Skeleton height={88} />
            <Skeleton height={88} />
          </>
        ) : error && !summary ? (
          <ErrorBox
            message={t('copq.loadFailed', { error })}
            onRetry={() => load(true)} />
        ) : summary ? (
          <>
            {/* Hero: total ₹ (lime accent bar only, never lime text
                semantics for warnings). */}
            <Card style={{ backgroundColor: C.card, borderColor: C.border }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                <View style={{
                  width: 4, height: 34, borderRadius: 2,
                  backgroundColor: C.primary,
                }} />
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={{
                    color: C.muted, fontFamily: FONT.semibold,
                    letterSpacing: 0.8, ...text(11, 14),
                  }}>{t('copq.total').toUpperCase()}</Text>
                  <Text style={{
                    color: C.text, fontFamily: FONT.heading,
                    fontVariant: ['tabular-nums'], ...text(28, 34),
                  }}>
                    {totalLabel(summary.total_inr, summary.event_count, noData)}
                  </Text>
                </View>
                {summary.demo_costs ? (
                  <View style={{
                    borderRadius: 999, borderWidth: 1,
                    borderColor: C.amber, backgroundColor: C.amberBg,
                    paddingHorizontal: 10, paddingVertical: 4,
                  }}>
                    <Text style={{
                      color: C.amberDark, fontFamily: FONT.mono,
                      letterSpacing: 0.6, ...text(10.5, 14),
                    }}>{t('copq.demoCosts')}</Text>
                  </View>
                ) : null}
              </View>
              <Text style={{ color: C.muted, marginTop: 8, ...text(12.5, 17) }}>
                {t('copq.periodNote', {
                  from: summary.date_from, to: summary.date_to,
                  fy: summary.fy_label,
                })}
                {' · '}{t('copq.events', { count: summary.event_count })}
              </Text>
              {summary.demo_costs ? (
                <Text style={{ color: C.amberDark, marginTop: 4, ...text(12.5, 17) }}>
                  {t('copq.demoNote')}
                </Text>
              ) : null}
            </Card>

            <View style={{ flexDirection: 'row', gap: S.sm }}>
              {[
                { label: t('copq.scrap'), cat: scrap },
                { label: t('copq.rework'), cat: rework },
              ].map(({ label, cat }) => (
                <Card key={label} style={{
                  flex: 1, backgroundColor: C.card, borderColor: C.border,
                }}>
                  <Text style={{
                    color: C.muted, fontFamily: FONT.semibold,
                    letterSpacing: 0.8, ...text(11, 14),
                  }}>{label.toUpperCase()}</Text>
                  <Text numberOfLines={1} adjustsFontSizeToFit style={{
                    color: C.text, fontFamily: FONT.heading,
                    fontVariant: ['tabular-nums'], marginTop: 4,
                    ...text(20, 25),
                  }}>
                    {totalLabel(cat?.total_inr, cat?.event_count ?? 0, noData)}
                  </Text>
                  <Text style={{ color: C.muted, marginTop: 2, ...text(12.5, 17) }}>
                    {t('copq.events', { count: cat?.event_count ?? 0 })}
                    {cat && cat.unpriced_count > 0
                      ? ` · ${cat.unpriced_count} UNPRICED` : ''}
                  </Text>
                </Card>
              ))}
            </View>

            <Card style={{ backgroundColor: C.card, borderColor: C.border }}>
              <Text style={{
                color: C.muted, fontFamily: FONT.semibold,
                letterSpacing: 0.8, ...text(11, 14),
              }}>{t('copq.topDriver').toUpperCase()}</Text>
              {driver && driver.total_inr !== null ? (
                <>
                  <View style={{
                    flexDirection: 'row', alignItems: 'baseline',
                    gap: 10, marginTop: 6,
                  }}>
                    <Text numberOfLines={2} style={{
                      flex: 1, color: C.text, fontFamily: FONT.heading,
                      ...text(16, 21),
                    }}>{driver.label}</Text>
                    <Text style={{
                      color: C.text, fontFamily: FONT.heading,
                      fontVariant: ['tabular-nums'], ...text(16, 21),
                    }}>{fmtINR(driver.total_inr)}</Text>
                  </View>
                  <View accessible
                    accessibilityLabel={driver.share_pct !== null
                      ? t('copq.share', { share: driver.share_pct }) : driver.label}
                    style={{
                      height: 8, borderRadius: 4, marginTop: 10,
                      backgroundColor: C.card2, overflow: 'hidden',
                    }}>
                    <View style={{
                      height: '100%', borderRadius: 4,
                      width: `${topDriverBarPct(driver)}%`,
                      backgroundColor: C.primary,
                    }} />
                  </View>
                  {driver.share_pct !== null ? (
                    <Text style={{
                      color: C.muted, marginTop: 6,
                      fontVariant: ['tabular-nums'], ...text(12.5, 17),
                    }}>{t('copq.share', { share: driver.share_pct })}</Text>
                  ) : null}
                </>
              ) : (
                <Text style={{ color: C.muted, marginTop: 6, ...text(14, 19) }}>
                  {t('copq.topDriverNone')}
                </Text>
              )}
            </Card>

            <Card style={{
              backgroundColor: summary.unpriced_count > 0
                ? C.amberBg : C.card,
              borderColor: summary.unpriced_count > 0
                ? C.amber : C.border,
            }}>
              <View style={{ flexDirection: 'row', gap: 10, alignItems: 'center' }}>
                <Icon
                  name={summary.unpriced_count > 0 ? 'alertTriangle' : 'checkCircle'}
                  size={20}
                  color={summary.unpriced_count > 0 ? C.amberDark : C.okDark} />
                <Text style={{
                  flex: 1, color: C.text, fontVariant: ['tabular-nums'],
                  ...text(13.5, 19),
                }}>
                  {summary.unpriced_count > 0
                    ? t('copq.unpricedNotice', { count: summary.unpriced_count })
                    : t('copq.allPriced')}
                </Text>
              </View>
            </Card>
          </>
        ) : null}
      </ScrollView>
    </Screen>
  );
}
